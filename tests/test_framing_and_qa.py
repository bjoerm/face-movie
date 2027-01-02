"""Unit tests for framing modes, alignment consistency, QA checks, sorting, and config validation."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pytest

from pydantic import ValidationError

from face_movie.check_images.check_images import check_and_process_images, evaluate_visibility, resolve_cpu_workers
from face_movie.check_images.landmarks import FaceLandmarksResult
from face_movie.generate_video.framing import (
    _dim_lut,
    _fill_quad,
    build_reference_landmarks,
    estimate_similarity_transform,
    build_initial_canvas,
    expanded_photo_quad,
    render_aligned_frame,
    render_frame_from_layer,
    render_photo_layer,
    render_stacked_frame,
)
from face_movie.generate_video.generate_video import build_video_filename, compute_total_video_duration, sort_images_chronologically
from face_movie.main import _format_duration, load_config, print_performance_summary
from face_movie.pydantic_models.pydantic_models import FaceMovieConfig, FramingConfig, ImageRaw, ImageRefined, PerformanceConfig, PersonConfig, QualityConfig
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

    frame_preserve = render_aligned_frame(img, landmarks, 1920, 1080, mode="preserve", background="blurred", focus_on_face=0.75)
    assert frame_preserve.shape == (1080, 1920, 3)
    # Left/right edges should be filled with blurred blue background, not black
    assert frame_preserve[:, 50].mean() > 50

    frame_black = render_aligned_frame(img, landmarks, 1920, 1080, mode="preserve", background="black", focus_on_face=0.75)
    assert frame_black[:, 10].sum() == 0

    frame_crop = render_aligned_frame(img, landmarks, 1920, 1080, mode="face_crop", background="blurred", focus_on_face=0.75)
    assert frame_crop.shape == (1080, 1920, 3)


def _landmarks_at(face_x: float, face_y: float, eye_distance: float = 120.0) -> dict[str, tuple[float, float]]:
    """Canonical 4-point landmarks for a face centred on (face_x, face_y) in source pixels."""
    d = eye_distance
    return {
        "left_eye": (face_x - d / 2.0, face_y),
        "right_eye": (face_x + d / 2.0, face_y),
        "nose_tip": (face_x, face_y + 0.58 * d),
        "mouth_center": (face_x, face_y + 1.12 * d),
    }


def test_stacked_background_keeps_previous_photo():
    # Two photos whose warped quads only partially overlap on the canvas.
    img_a = np.full((900, 600, 3), (200, 30, 30), dtype=np.uint8)
    img_b = np.full((900, 600, 3), (30, 30, 200), dtype=np.uint8)

    matrix_a, layer_a, mask_a = render_photo_layer(img_a, _landmarks_at(120.0, 300.0), 1920, 1080, mode="preserve", focus_on_face=0.75)
    _, layer_b, mask_b = render_photo_layer(img_b, _landmarks_at(480.0, 300.0), 1920, 1080, mode="preserve", focus_on_face=0.75)

    canvas = build_initial_canvas(img_a, 1920, 1080, "black")
    quad_a = expanded_photo_quad(matrix_a, 900, 600, 10)
    _, canvas = render_stacked_frame(canvas, layer_a, mask_a, quad_a, border_width=10, background_dim=0.75)
    frame_b, _ = render_stacked_frame(canvas, layer_b, mask_b, None, border_width=0, background_dim=0.75)

    # A pixel covered by photo A but not by photo B: dimmed red instead of black.
    x, y = 1334, 532
    assert mask_a[y, x] > 0 and mask_b[y, x] == 0
    assert frame_b[y, x, 0] > 100
    assert frame_b[y, x, 2] < 40

    # The same pixel on a black canvas stays black, proving the value comes from photo A.
    frame_b_on_black, _ = render_stacked_frame(
        build_initial_canvas(img_a, 1920, 1080, "black"), layer_b, mask_b, None, border_width=0, background_dim=0.75
    )
    assert frame_b_on_black[y, x].sum() == 0


def test_background_dim_does_not_compound():
    img_a = np.full((900, 600, 3), (200, 30, 30), dtype=np.uint8)
    img_b = np.full((900, 600, 3), (30, 200, 30), dtype=np.uint8)
    img_c = np.full((900, 600, 3), (30, 30, 200), dtype=np.uint8)

    matrix_a, layer_a, mask_a = render_photo_layer(img_a, _landmarks_at(120.0, 300.0), 1920, 1080, mode="preserve", focus_on_face=0.75)
    _, layer_b, mask_b = render_photo_layer(img_b, _landmarks_at(480.0, 300.0), 1920, 1080, mode="preserve", focus_on_face=0.75)
    _, layer_c, mask_c = render_photo_layer(img_c, _landmarks_at(300.0, 300.0), 1920, 1080, mode="preserve", focus_on_face=0.75)

    x, y = 1334, 532  # covered by A only

    canvas = build_initial_canvas(img_a, 1920, 1080, "black")
    _, canvas = render_stacked_frame(canvas, layer_a, mask_a, None, border_width=0, background_dim=0.75)
    frame_in_b, canvas = render_stacked_frame(canvas, layer_b, mask_b, None, border_width=0, background_dim=0.75)
    frame_in_c, _ = render_stacked_frame(canvas, layer_c, mask_c, None, border_width=0, background_dim=0.75)

    assert frame_in_b[y, x, 0] == frame_in_c[y, x, 0] > 0


def test_photo_border_drawn_outside_photo():
    img = np.full((900, 600, 3), (200, 30, 30), dtype=np.uint8)
    landmarks = _landmarks_at(300.0, 300.0)

    frame = render_aligned_frame(img, landmarks, 1920, 1080, mode="preserve", background="black", focus_on_face=0.75, border_width=10)
    # Just outside the warped photo edge -> white frame; just inside -> photo colour.
    assert tuple(int(v) for v in frame[500, 1252]) == (255, 255, 255)
    assert tuple(int(v) for v in frame[500, 1240]) == (200, 30, 30)

    frame_no_border = render_aligned_frame(img, landmarks, 1920, 1080, mode="preserve", background="black", focus_on_face=0.75, border_width=0)
    assert frame_no_border[500, 1252].sum() == 0


def test_photo_border_stacks_on_canvas():
    img = np.full((900, 600, 3), (200, 30, 30), dtype=np.uint8)
    matrix, layer, mask = render_photo_layer(img, _landmarks_at(300.0, 300.0), 1920, 1080, mode="preserve", focus_on_face=0.75)
    quad = expanded_photo_quad(matrix, 900, 600, 10)

    canvas = build_initial_canvas(img, 1920, 1080, "black")
    _, canvas = render_stacked_frame(canvas, layer, mask, quad, border_width=10, background_dim=0.75)

    # The border is stored at full brightness, so it stays visible (dimmed) under a later photo.
    assert canvas[500, 1252, 0] == 255


def _naive_composite(layer_rgb: np.ndarray, layer_mask: np.ndarray, base_rgb: np.ndarray) -> np.ndarray:
    """The straightforward float32 blend the fast composite must reproduce exactly."""
    alpha = (layer_mask.astype(np.float32) / 255.0)[..., None]
    composited = layer_rgb.astype(np.float32) * alpha + base_rgb.astype(np.float32) * (1.0 - alpha)
    return np.clip(composited, 0, 255).astype(np.uint8)


def test_fast_composite_matches_naive_blend():
    """The LUT/bbox composite must be pixel-identical to the naive float blend, including the anti-aliased edge."""
    rng = np.random.default_rng(7)
    img = rng.integers(0, 256, size=(900, 600, 3), dtype=np.uint8)

    # A rolled face makes the warped quad non-axis-aligned, which is what produces the 0 < mask < 255 band.
    angle = np.deg2rad(12.0)
    cos_a, sin_a = float(np.cos(angle)), float(np.sin(angle))
    landmarks = {
        key: (300.0 + cos_a * (x - 300.0) - sin_a * (y - 300.0), 300.0 + sin_a * (x - 300.0) + cos_a * (y - 300.0))
        for key, (x, y) in _landmarks_at(300.0, 300.0, eye_distance=260.0).items()
    }
    matrix, layer, mask = render_photo_layer(img, landmarks, 640, 480, mode="preserve", focus_on_face=0.9)
    quad = expanded_photo_quad(matrix, 900, 600, 6)

    # The test is only meaningful if the mask really carries a 0 < mask < 255 boundary band.
    assert ((mask > 0) & (mask < 255)).sum() > 0

    canvas = rng.integers(0, 256, size=(480, 640, 3), dtype=np.uint8)
    canvas_untouched = canvas.copy()

    for border_width in (0, 6):
        for dim in (0.0, 0.33, 0.75, 1.0):
            frame, updated = render_stacked_frame(canvas, layer, mask, quad, border_width=border_width, background_dim=dim)

            dimmed = np.clip(canvas.astype(np.float32) * dim, 0, 255).astype(np.uint8)
            stored = canvas.copy()
            if border_width > 0:
                _fill_quad(dimmed, quad, (255, 255, 255))
                _fill_quad(stored, quad, (255, 255, 255))

            assert np.array_equal(frame, _naive_composite(layer, mask, dimmed))
            assert np.array_equal(updated, _naive_composite(layer, mask, stored))

    base = rng.integers(0, 256, size=(480, 640, 3), dtype=np.uint8)
    untouched = base.copy()
    naive_base = base.copy()
    _fill_quad(naive_base, quad, (255, 255, 255))
    assert np.array_equal(render_frame_from_layer(base, layer, mask, quad, 6), _naive_composite(layer, mask, naive_base))
    assert np.array_equal(base, untouched)  # the base canvas must not be modified in place
    assert np.array_equal(canvas, canvas_untouched)


def test_dim_lut_matches_float_dimming():
    """A 256-entry LUT must truncate exactly like the float multiply it replaces."""
    rng = np.random.default_rng(11)
    values = rng.integers(0, 256, size=(1, 256, 3), dtype=np.uint8)
    for dim in (0.0, 0.33, 0.5, 0.75, 0.9, 1.0):
        assert np.array_equal(cv2.LUT(values, _dim_lut(dim)), np.clip(values.astype(np.float32) * dim, 0, 255).astype(np.uint8))


def test_framing_config_border_and_dim_bounds():
    cfg = FaceMovieConfig(person=PersonConfig(name="Max Mustermann"), framing=FramingConfig(photo_border_width=0))
    assert cfg.framing.photo_border_width == 0
    assert cfg.framing.stack_previous_photos is True
    assert cfg.framing.background == "black"

    with pytest.raises(ValidationError):
        FramingConfig(photo_border_width=-1)
    with pytest.raises(ValidationError):
        FramingConfig(background_dim=1.5)


def test_similarity_transform_aligns_eyes_consistently():
    ref = build_reference_landmarks(1920, 1080, mode="preserve", focus_on_face=0.75)
    # Tilted and shifted face
    src_landmarks = {
        "left_eye": (310.0, 220.0),
        "right_eye": (410.0, 240.0),
        "nose_tip": (348.0, 288.0),
        "mouth_center": (338.0, 340.0),
    }
    M = estimate_similarity_transform(src_landmarks, 1920, 1080, mode="preserve", focus_on_face=0.75)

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

    img_bytes = _make_jpeg_bytes(size=(1000, 500), xmp_xml=SAMPLE_MWG_XMP, dto="2020:01:01 12:00:00")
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
    res_skip = check_and_process_images([ImageRaw(path=img_path, image=img_bytes)], cfg_no_vis, landmark_detector=_FixedDetector(inverted), show_progress=False)
    assert len(res_skip.accepted) == 1


def test_missing_timestamp_data_excluded(tmp_path: Path):
    class _GoodDetector:
        def detect_in_region(self, image_rgb, face_region, pad_ratio=0.35):
            return FaceLandmarksResult(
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

    img_bytes = _make_jpeg_bytes(size=(1000, 500), xmp_xml=SAMPLE_MWG_XMP)  # no timestamp
    img_path = tmp_path / "no_date.jpg"
    img_path.write_bytes(img_bytes)

    cfg = FaceMovieConfig(
        person=PersonConfig(name="Max Mustermann"),
        quality=QualityConfig(min_face_size_px=100, max_upscale_factor=1.25),
    )
    res = check_and_process_images([ImageRaw(path=img_path, image=img_bytes)], cfg, landmark_detector=_GoodDetector(), show_progress=False)
    assert len(res.accepted) == 0
    assert res.summary.missing_date_count == 1
    assert res.excluded[0].reason_code == "missing_timestamp_data"


def test_skip_similar_images_within_24h(tmp_path: Path):
    import io
    from PIL import Image

    class _GoodDetector:
        def detect_in_region(self, image_rgb, face_region, pad_ratio=0.35):
            return FaceLandmarksResult(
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

    def _textured_jpeg(pattern: str, dto: str) -> bytes:
        arr = np.zeros((500, 1000, 3), dtype=np.uint8)
        if pattern == "gradient":
            arr[:, :, 0] = np.linspace(0, 255, 1000, dtype=np.uint8)[None, :]
            arr[:, :, 1] = np.linspace(0, 200, 500, dtype=np.uint8)[:, None]
        else:
            arr[:, :, 2] = np.linspace(255, 0, 1000, dtype=np.uint8)[None, :]
            arr[100:400, 300:700, 1] = 220
        pil = Image.fromarray(arr)
        exif = Image.Exif()
        exif[306] = dto
        buf = io.BytesIO()
        pil.save(buf, format="JPEG", exif=exif.tobytes())
        raw = buf.getvalue()
        xmp_payload = b"http://ns.adobe.com/xap/1.0/\x00" + SAMPLE_MWG_XMP.encode("utf-8")
        app1 = b"\xff\xe1" + (len(xmp_payload) + 2).to_bytes(2, "big") + xmp_payload
        return raw[:2] + app1 + raw[2:]

    b1 = _textured_jpeg("gradient", "2022:06:01 10:00:00")
    b2 = _textured_jpeg("gradient", "2022:06:01 12:00:00")  # same scene, 2h later -> skip
    b3 = _textured_jpeg("gradient", "2022:06:02 11:00:00")  # same scene, 25h after b1 -> keep!
    b4 = _textured_jpeg("distinct", "2022:06:01 11:00:00")  # different scene, 1h later -> keep!

    imgs = []
    for name, data in [("1.jpg", b1), ("2.jpg", b2), ("3.jpg", b3), ("4.jpg", b4)]:
        p = tmp_path / name
        p.write_bytes(data)
        imgs.append(ImageRaw(path=p, image=data))

    cfg = FaceMovieConfig(
        person=PersonConfig(name="Max Mustermann"),
        quality=QualityConfig(min_face_size_px=100, max_upscale_factor=1.25, skip_similar_images=True),
    )
    res = check_and_process_images(imgs, cfg, landmark_detector=_GoodDetector(), show_progress=False)
    assert [x.path.name for x in res.accepted] == ["1.jpg", "3.jpg", "4.jpg"]
    assert [e.reason_code for e in res.excluded] == ["similar_image"]

    cfg_off = cfg.model_copy(update={"quality": cfg.quality.model_copy(update={"skip_similar_images": False})})
    res_off = check_and_process_images(imgs, cfg_off, landmark_detector=_GoodDetector(), show_progress=False)
    assert len(res_off.accepted) == 4


def test_orb_similarity_catches_rotation_crop_and_keeps_distinct():
    import cv2

    from face_movie.check_images.check_images import (
        SIMILARITY_MIN_INLIERS,
        are_images_similar,
        compute_image_fingerprint,
        compute_orb_features,
        decode_upright_rgb,
    )

    sample_dir = Path(__file__).parent / "sample_images"
    base_rgb, _, _, _, _ = decode_upright_rgb((sample_dir / "wiki_jennifer_aniston_2008.jpg").read_bytes())
    base_fp = compute_image_fingerprint(base_rgb)
    base_orb = compute_orb_features(base_rgb)
    h, w = base_rgb.shape[:2]

    # Rotated copies (5 deg, 10 deg) slip past 32x32 cosine but are caught by ORB+RANSAC.
    for deg in (5, 10):
        rot_m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), deg, 1.0)
        rot_rgb = cv2.warpAffine(base_rgb, rot_m, (w, h), borderMode=cv2.BORDER_REFLECT_101)
        is_dup, cos_sim, inliers, method = are_images_similar(
            base_fp,
            base_orb,
            compute_image_fingerprint(rot_rgb),
            compute_orb_features(rot_rgb),
            similarity_threshold=0.95,
        )
        assert is_dup, f"rotation {deg} deg was missed (cos={cos_sim:.4f}, inliers={inliers})"
        assert cos_sim < 0.95
        assert method == "orb_inliers"
        assert inliers >= SIMILARITY_MIN_INLIERS

    # Cropped copies (8%, 15%) slip past 32x32 cosine but are caught by ORB+RANSAC.
    for frac in (0.08, 0.15):
        dy, dx = int(h * frac), int(w * frac)
        crop_rgb = base_rgb[dy : h - dy, dx : w - dx]
        is_dup, cos_sim, inliers, method = are_images_similar(
            base_fp,
            base_orb,
            compute_image_fingerprint(crop_rgb),
            compute_orb_features(crop_rgb),
            similarity_threshold=0.95,
        )
        assert is_dup, f"crop {frac:.0%} was missed (cos={cos_sim:.4f}, inliers={inliers})"
        assert cos_sim < 0.95
        assert method == "orb_inliers"
        assert inliers >= SIMILARITY_MIN_INLIERS

    # Distinct photos must remain distinct.
    rgb_a, _, _, _, _ = decode_upright_rgb((sample_dir / "wiki_jennifer_aniston_2011.jpg").read_bytes())
    rgb_b, _, _, _, _ = decode_upright_rgb((sample_dir / "wiki_jennifer_aniston_2012.jpg").read_bytes())
    is_dup, _, inliers, method = are_images_similar(
        compute_image_fingerprint(rgb_a),
        compute_orb_features(rgb_a),
        compute_image_fingerprint(rgb_b),
        compute_orb_features(rgb_b),
        similarity_threshold=0.95,
    )
    assert not is_dup
    assert inliers < SIMILARITY_MIN_INLIERS
    assert method == ""


def test_orb_similarity_handles_flat_and_tiny_images():
    from face_movie.check_images.check_images import (
        are_images_similar,
        compute_image_fingerprint,
        compute_orb_features,
    )

    flat = np.full((64, 64, 3), 240, dtype=np.uint8)
    fp = compute_image_fingerprint(flat)
    kp, des = compute_orb_features(flat)
    assert kp.shape == (0, 2)
    assert des is None

    is_dup, cos_sim, inliers, method = are_images_similar(fp, (kp, des), fp, (kp, des), similarity_threshold=0.95)
    assert is_dup
    assert cos_sim == 1.0
    assert inliers == 0
    assert method == "fingerprint"

    tiny = np.arange(8 * 8 * 3, dtype=np.uint8).reshape(8, 8, 3)
    tiny_kp, tiny_des = compute_orb_features(tiny)
    assert tiny_kp.ndim == 2 and tiny_kp.shape[1] == 2
    assert tiny_des is None or tiny_des.shape[1] == 32


def test_max_images_per_same_quarter_random_sampling(tmp_path: Path):
    from face_movie.check_images.check_images import apply_quarter_limit

    def _make_refined(name: str, dt: datetime) -> ImageRefined:
        p = tmp_path / name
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

    # Q1: 1 img, Q2: 0 imgs, Q3: 5 imgs, Q4: 5 imgs -> total 11 in 2021, plus 1 in 2022
    imgs_2021 = (
        [_make_refined("q1_0.jpg", datetime(2021, 2, 1))]
        + [_make_refined(f"q3_{i}.jpg", datetime(2021, 7, 1 + i)) for i in range(5)]
        + [_make_refined(f"q4_{i}.jpg", datetime(2021, 10, 1 + i)) for i in range(5)]
    )
    img_2022 = _make_refined("2022_0.jpg", datetime(2022, 5, 1))
    all_imgs = imgs_2021 + [img_2022]

    # Each quarter is capped on its own: a sparse quarter keeps everything it has.
    kept_3, ex_3 = apply_quarter_limit(all_imgs, limit=3)
    assert len([x for x in kept_3 if x.path.name.startswith("q1_")]) == 1
    assert len([x for x in kept_3 if x.path.name.startswith("q3_")]) == 3
    assert len([x for x in kept_3 if x.path.name.startswith("q4_")]) == 3
    assert any(x.path.name == "2022_0.jpg" for x in kept_3)
    assert len(kept_3) == 8
    assert len(ex_3) == 4
    assert all(e.reason_code == "max_images_per_same_quarter_reached" for e in ex_3)
    assert all(e.details["quarter_total"] == 5 for e in ex_3)

    kept_2, ex_2 = apply_quarter_limit(all_imgs, limit=2)
    assert len([x for x in kept_2 if x.path.name.startswith("q1_")]) == 1
    assert len([x for x in kept_2 if x.path.name.startswith("q3_")]) == 2
    assert len([x for x in kept_2 if x.path.name.startswith("q4_")]) == 2
    assert len(ex_2) == 6
    assert all(e.reason_code == "max_images_per_same_quarter_reached" for e in ex_2)


def test_max_images_per_same_quarter_none_in_toml(tmp_path: Path):
    toml_file = tmp_path / "cfg.toml"
    toml_file.write_text(
        '[person]\nname = "Test"\n[quality]\nmax_images_per_same_quarter = "none"\n',
        encoding="utf-8",
    )
    cfg = load_config(toml_file)
    assert cfg.quality.max_images_per_same_quarter is None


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


def test_cpu_workers_default_is_all_cores_but_one(tmp_path: Path):
    import os

    cfg = FaceMovieConfig(person=PersonConfig(name="Max Mustermann"))
    assert cfg.performance.cpu_workers is None
    assert resolve_cpu_workers(cfg) == max(1, (os.cpu_count() or 1) - 1)

    # Explicit values are honoured, and 'auto'/'none' in TOML mean "all cores but one".
    assert resolve_cpu_workers(cfg.model_copy(update={"performance": PerformanceConfig(cpu_workers=1)})) == 1
    assert resolve_cpu_workers(cfg.model_copy(update={"performance": PerformanceConfig(cpu_workers=4)})) == 4

    toml_file = tmp_path / "perf.toml"
    toml_file.write_text('[person]\nname = "Test"\n[performance]\ncpu_workers = "auto"\n', encoding="utf-8")
    assert load_config(toml_file).performance.cpu_workers is None

    toml_file.write_text('[person]\nname = "Test"\n[performance]\ncpu_workers = 3\n', encoding="utf-8")
    assert load_config(toml_file).performance.cpu_workers == 3

    # Fewer than one worker is rejected.
    with pytest.raises(ValidationError):
        PerformanceConfig(cpu_workers=0)


def test_litert_noise_filter_keeps_warnings(capfd):
    import os

    from face_movie.check_images.landmarks import _LITERT_NOISE_RE, _silence_litert_noise

    noise = [
        "INFO: [environment.cc:36] Creating LiteRT environment with options",
        "INFO: INFO: INFO: [accelerator_registry.cc:54] RegisterAccelerator: ptr=000001F401C5E4D0, name=CpuAccelerator",
        "[cpu_registry.cc:75] XNNPACK CPU accelerator registered.",
        "INFO: Created TensorFlow Lite XNNPACK delegate for CPU.",
        "INFO: [compiled_model.cc:1277] Flatbuffer model initialized directly from incoming litert model.",
        "INFO: [accelerator_registry.cc:43] DestroyAccelerator: ptr=000001F2392297D0, name=CpuAccelerator",
        "",
    ]
    for line in noise:
        assert _LITERT_NOISE_RE.match(line), line

    kept = [
        "W [landmark_detector.cc:12] Failed to load model.",
        "ERROR: something went wrong",
        "Traceback (most recent call last):",
    ]
    for line in kept:
        assert not _LITERT_NOISE_RE.match(line), line

    # The context manager drops C++-level noise but re-emits anything else on stderr.
    with _silence_litert_noise():
        os.write(2, b"INFO: [cpu_registry.cc:75] XNNPACK CPU accelerator registered.\n")
        os.write(2, b"W [foo.cc:1] real problem\n")
    captured = capfd.readouterr().err
    assert "W [foo.cc:1] real problem" in captured
    assert "XNNPACK CPU accelerator registered" not in captured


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


def test_generated_video_filename():
    """'<YYYYMMDD> - <first name> (<x>sec, <n>pics) - Face Movie.mp4' with the run date, whole seconds, and image count."""
    assert (
        build_video_filename("Jennifer Aniston", 75.0, 354, run_date=datetime(2026, 12, 21).date())
        == "20261221 - Jennifer (75sec, 354pics) - Face Movie.mp4"
    )

    # Only the given name of a 'Firstname Lastname' face tag is used; single-token tags stay as they are.
    assert (
        build_video_filename("Cher", 0.4, 1, run_date=datetime(2026, 1, 5).date())
        == "20260105 - Cher (0sec, 1pics) - Face Movie.mp4"
    )

    # Seconds are rounded to whole numbers.
    assert (
        build_video_filename("Jean-Marie Le Pen", 87.6, 42, run_date=datetime(2026, 12, 21).date())
        == "20261221 - Jean-Marie (88sec, 42pics) - Face Movie.mp4"
    )

    # Characters a Windows file name cannot carry are dropped, umlauts survive.
    assert (
        build_video_filename('Fo<>"bar Baz', 10.0, 7, run_date=datetime(2026, 12, 21).date())
        == "20261221 - Fo bar (10sec, 7pics) - Face Movie.mp4"
    )
    assert (
        build_video_filename("Müller", 10.0, 7, run_date=datetime(2026, 12, 21).date())
        == "20261221 - Müller (10sec, 7pics) - Face Movie.mp4"
    )

    # A name without a usable token falls back to the date only.
    assert (
        build_video_filename('""', 10.0, 7, run_date=datetime(2026, 12, 21).date())
        == "20261221 (10sec, 7pics) - Face Movie.mp4"
    )


def test_format_duration_and_performance_summary(capsys):
    assert _format_duration(5.2) == "5 sec"
    assert _format_duration(78.4) == "78 sec"
    assert _format_duration(214.0, use_minutes=True) == "3min, 34 sec"
    assert _format_duration(45.0, use_minutes=True) == "45 sec"
    assert _format_duration(-1.0) == "0 sec"

    print_performance_summary(
        [
            ("Start up", 5.0),
            ("Reading images", 18.0),
            ("Checking images", 60.0),
            ("Pre-processing of the images", 43.0),
            ("Rendering face movie", 54.0),
        ],
        180.0,
    )
    out = capsys.readouterr().out
    assert "Start up (5 sec)" in out
    assert "Checking images (60 sec)" in out
    assert "Pre-processing of the images (43 sec)" in out
    assert "Rendering face movie (54 sec)" in out
    assert "=== Total: 3min, 0 sec ===" in out


def test_invalid_config_errors(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "missing.toml")

    bad_toml = tmp_path / "bad.toml"
    bad_toml.write_text('[person]\nname = "Test"\n[framing]\nmode = "invalid_mode"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid configuration"):
        load_config(bad_toml)
