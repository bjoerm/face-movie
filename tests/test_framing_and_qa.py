"""Unit tests for framing modes, alignment consistency, QA checks, sorting, and config validation."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from face_movie.check_images.check_images import check_and_process_images, evaluate_visibility
from face_movie.check_images.landmarks import FaceLandmarksResult
from face_movie.generate_video.framing import (
    build_reference_landmarks,
    estimate_similarity_transform,
    render_aligned_frame,
)
from face_movie.generate_video.generate_video import compute_total_video_duration, sort_images_chronologically
from face_movie.main import load_config
from face_movie.pydantic_models.pydantic_models import FaceMovieConfig, ImageRaw, ImageRefined, PersonConfig, QualityConfig
from tests.test_metadata import SAMPLE_MWG_XMP, _make_jpeg_bytes


def test_preserve_vs_face_crop_and_blurred_background():
    # Portrait image (600x900) with a bright blue center
    img = np.full((900, 600, 3), (40, 120, 220), dtype=np.uint8)
    landmarks = {
        "left_eye": (240.0, 300.0),
        "right_eye": (360.0, 300.0),
        "nose_tip": (300.0, 370.0),
        "mouth_center": (300.0, 435.0),
    }

    frame_preserve = render_aligned_frame(img, landmarks, 1920, 1080, mode="preserve", background="blurred", face_margin=0.25)
    assert frame_preserve.shape == (1080, 1920, 3)
    # Left/right edges should be filled with blurred blue background, not black
    assert frame_preserve[:, 50].mean() > 50

    frame_black = render_aligned_frame(img, landmarks, 1920, 1080, mode="preserve", background="black", face_margin=0.25)
    assert frame_black[:, 10].sum() == 0

    frame_crop = render_aligned_frame(img, landmarks, 1920, 1080, mode="face_crop", background="blurred", face_margin=0.25)
    assert frame_crop.shape == (1080, 1920, 3)


def test_similarity_transform_aligns_eyes_consistently():
    ref = build_reference_landmarks(1920, 1080, mode="preserve", face_margin=0.25)
    # Tilted and shifted face
    src_landmarks = {
        "left_eye": (310.0, 220.0),
        "right_eye": (410.0, 240.0),
        "nose_tip": (348.0, 288.0),
        "mouth_center": (338.0, 340.0),
    }
    M = estimate_similarity_transform(src_landmarks, 1920, 1080, mode="preserve", face_margin=0.25)

    for key in ("left_eye", "right_eye"):
        px, py = src_landmarks[key]
        mapped = M @ np.array([px, py, 1.0], dtype=np.float32)
        rx, ry = ref[key]
        assert np.hypot(mapped[0] - rx, mapped[1] - ry) < 3.0


def test_visibility_and_qa_switches(tmp_path: Path):
    inverted = FaceLandmarksResult(
        left_eye=(200.0, 100.0),
        right_eye=(100.0, 100.0),  # swapped!
        nose_tip=(150.0, 150.0),
        mouth_left=(120.0, 200.0),
        mouth_right=(180.0, 200.0),
        mouth_center=(150.0, 200.0),
        inter_ocular_px=100.0,
        roll_deg=180.0,
        yaw_ratio=0.0,
        inside_region_ratio=1.0,
    )
    ok, _ = evaluate_visibility(inverted, max_roll_deg=35.0, max_yaw_ratio=0.45)
    assert not ok

    # Check QA upscale & visibility toggle on synthetic image
    class _FixedDetector:
        def __init__(self, res: FaceLandmarksResult):
            self.res = res

        def detect_in_region(self, image_rgb, face_region, pad_ratio=0.35):
            return self.res

    img_bytes = _make_jpeg_bytes(size=(1000, 500), xmp_xml=SAMPLE_MWG_XMP)
    img_path = tmp_path / "p.jpg"
    img_path.write_bytes(img_bytes)

    good_lm = FaceLandmarksResult(
        left_eye=(440.0, 220.0),
        right_eye=(560.0, 220.0),
        nose_tip=(500.0, 280.0),
        mouth_left=(470.0, 330.0),
        mouth_right=(530.0, 330.0),
        mouth_center=(500.0, 330.0),
        inter_ocular_px=120.0,
        roll_deg=0.0,
        yaw_ratio=0.0,
        inside_region_ratio=1.0,
    )
    cfg = FaceMovieConfig(
        person=PersonConfig(name="Max Mustermann"),
        quality=QualityConfig(min_face_size_px=100, max_upscale_factor=1.25, check_visibility=True),
    )
    res = check_and_process_images([ImageRaw(path=img_path, image=img_bytes)], cfg, landmark_detector=_FixedDetector(good_lm))
    assert len(res.accepted) == 1

    # With check_visibility=True and inverted landmarks -> excluded
    res_bad = check_and_process_images([ImageRaw(path=img_path, image=img_bytes)], cfg, landmark_detector=_FixedDetector(inverted))
    assert len(res_bad.accepted) == 0
    assert res_bad.excluded[0].reason_code == "visibility_failed"

    # With check_visibility=False -> not excluded by visibility
    cfg_no_vis = cfg.model_copy(update={"quality": cfg.quality.model_copy(update={"check_visibility": False})})
    res_skip = check_and_process_images([ImageRaw(path=img_path, image=img_bytes)], cfg_no_vis, landmark_detector=_FixedDetector(inverted))
    assert len(res_skip.accepted) == 1


def test_corrupted_image_handled(tmp_path: Path):
    bad_path = tmp_path / "corrupt.jpg"
    bad_bytes = b"not a jpeg"
    bad_path.write_bytes(bad_bytes)

    class _NoopDetector:
        def detect_in_region(self, *args, **kwargs):
            return None

    cfg = FaceMovieConfig(person=PersonConfig(name="Max Mustermann"))
    res = check_and_process_images([ImageRaw(path=bad_path, image=bad_bytes)], cfg, landmark_detector=_NoopDetector())
    assert len(res.accepted) == 0
    assert res.excluded[0].reason_code == "decode_error"


def test_chronological_sort_and_duration_math(tmp_path: Path):
    f1 = tmp_path / "b_no_date.jpg"
    f2 = tmp_path / "a_no_date.jpg"
    f3 = tmp_path / "dated_2022.jpg"
    f4 = tmp_path / "dated_2020.jpg"
    for f in (f1, f2, f3, f4):
        f.write_bytes(b"x")

    def _ref(p: Path, dt: datetime | None) -> ImageRefined:
        return ImageRefined(
            path=p,
            image=b"x",
            image_resolution=(100, 100),
            face_region=(0, 0, 50, 50),
            face_resolution=(50, 50),
            person_name="Test",
            region_source="embedded_mwg",
            creation_date=dt,
        )

    ordered = sort_images_chronologically(
        [_ref(f1, None), _ref(f3, datetime(2022, 1, 1)), _ref(f2, None), _ref(f4, datetime(2020, 1, 1))]
    )
    assert [x.path.name for x in ordered] == ["dated_2020.jpg", "dated_2022.jpg", "a_no_date.jpg", "b_no_date.jpg"]

    assert compute_total_video_duration(0, 1.0, "crossfade", 0.3) == 0.0
    assert compute_total_video_duration(1, 1.0, "crossfade", 0.3) == 1.0
    assert abs(compute_total_video_duration(3, 1.0, "crossfade", 0.3) - 3.6) < 1e-9
    assert abs(compute_total_video_duration(3, 1.0, "none", 0.3) - 3.0) < 1e-9


def test_invalid_config_errors(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "missing.toml")

    bad_toml = tmp_path / "bad.toml"
    bad_toml.write_text('[person]\nname = "Test"\n[framing]\nmode = "invalid_mode"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid configuration"):
        load_config(bad_toml)
