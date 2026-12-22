"""Tests that the order-dependent filters run before the photo bytes are attached."""

from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path

from PIL import Image

from face_movie.check_images.check_images import check_and_process_images
from face_movie.check_images.landmarks import FaceLandmarksResult
from face_movie.pydantic_models.pydantic_models import (
    FaceMovieConfig,
    ImageRaw,
    PathsConfig,
    PersonConfig,
    PerformanceConfig,
    QualityConfig,
)

PERSON = "Jennifer Aniston"


def _tiny_jpeg() -> bytes:
    buf = io.BytesIO()
    # A gradient keeps the Laplacian variance above zero, so the blur check can pass.
    Image.frombytes("L", (8, 8), bytes(range(64))).save(buf, format="JPEG", quality=100)
    return buf.getvalue()


class _NullDetector:
    """Detector stub that finds no landmarks, so only the region/date logic is exercised."""

    def detect_in_region(self, rgb_image, pixel_box):  # noqa: ANN001, ARG002
        return None

    def close(self) -> None:
        return None


class _FixedDetector:
    """Detector stub returning plausible landmarks for the tiny 8x8 test photo."""

    def detect_in_region(self, rgb_image, pixel_box, pad_ratio=0.35):  # noqa: ANN001, ARG002
        return FaceLandmarksResult(
            left_eye=(2.0, 3.0),
            right_eye=(6.0, 3.0),
            nose_tip=(4.0, 5.0),
            mouth_left=(3.0, 6.5),
            mouth_right=(5.0, 6.5),
            mouth_center=(4.0, 6.5),
            inter_ocular_px=4.0,
            roll_deg=0.0,
            yaw_ratio=0.0,
            inside_region_ratio=1.0,
        )

    def close(self) -> None:
        return None


def _config(tmp_path: Path, **quality) -> FaceMovieConfig:
    return FaceMovieConfig(
        paths=PathsConfig(input_dir=tmp_path, output_dir=tmp_path),
        person=PersonConfig(name=PERSON),
        quality=QualityConfig(
            min_face_size_px=1,
            max_upscale_factor=100.0,
            check_visibility=False,
            **quality,
        ),
        performance=PerformanceConfig(cpu_workers=1),
    )


def test_quarter_sampling_discards_without_reading_bytes(tmp_path: Path, monkeypatch) -> None:
    """Photos the quarter sampler never picks must not be opened, not even once."""
    raw_cls = ImageRaw
    original = raw_cls.load_bytes
    reads: list[Path] = []

    def counting_load_bytes(self: ImageRaw) -> bytes:
        reads.append(self.path)
        return original(self)

    monkeypatch.setattr(raw_cls, "load_bytes", counting_load_bytes)

    for idx in range(3):
        path = tmp_path / f"photo_{idx}.jpg"
        path.write_bytes(_tiny_jpeg())

    # All three photos fall into Q1 of 2010, so one quarter has to settle at one photo.
    images = [
        ImageRaw(
            path=tmp_path / f"photo_{idx}.jpg",
            db_face_region=(0, 0, 8, 8),
            db_creation_date=datetime(2010, 1, 1 + idx, 0, 0, 0),
        )
        for idx in range(3)
    ]
    cfg = _config(tmp_path, skip_similar_images=False, max_images_per_same_quarter=1)
    cfg = cfg.model_copy(update={"paths": cfg.paths.model_copy(update={"input_source": "digikam_db"})})
    result = check_and_process_images(images, cfg, landmark_detector=_FixedDetector(), show_progress=False)

    assert result.summary.accepted == 1
    assert result.summary.excluded_by_reason == {}
    assert result.summary.checked == 1
    assert result.summary.skipped_by_sampling == 2
    # The two photos the sampler did not offer are never opened at all, and they are not
    # even reported as excluded: the quarter settled without them.
    assert len(reads) == 1
    assert result.accepted[0].image


def test_blur_score_only_measured_when_checked(tmp_path: Path) -> None:
    """qa_details reports a blur score only when the blur check is enabled."""
    path = tmp_path / "photo.jpg"
    path.write_bytes(_tiny_jpeg())
    raw = ImageRaw(path=path, db_face_region=(0, 0, 8, 8), db_creation_date=datetime(2010, 1, 1))

    off = _config(tmp_path, check_blur=False)
    result = check_and_process_images([raw], off, landmark_detector=_FixedDetector(), show_progress=False)
    assert result.summary.accepted == 1
    assert result.accepted[0].qa_details["blur_score"] is None

    on = _config(tmp_path, check_blur=True, blur_threshold=0.001)
    result = check_and_process_images([raw], on, landmark_detector=_FixedDetector(), show_progress=False)
    assert result.summary.accepted == 1
    assert isinstance(result.accepted[0].qa_details["blur_score"], float)
