"""Tests for quality.blur_check_after date cutoff."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from face_movie.check_images.check_images import _check_single_image
from face_movie.check_images.landmarks import FaceLandmarksResult
from face_movie.pydantic_models.pydantic_models import FaceMovieConfig, ImageRaw, PersonConfig, QualityConfig


class _DummyDetector:
    def detect_in_region(self, image_rgb, face_region):  # noqa: ANN001, ANN201
        return FaceLandmarksResult(
            left_eye=(100.0, 120.0),
            right_eye=(200.0, 120.0),
            nose_tip=(150.0, 175.0),
            mouth_left=(115.0, 230.0),
            mouth_right=(185.0, 230.0),
            mouth_center=(150.0, 230.0),
            inter_ocular_px=100.0,
            roll_deg=0.0,
            yaw_ratio=0.0,
            inside_region_ratio=1.0,
        )


def test_blur_check_after_validation() -> None:
    assert QualityConfig(blur_check_after="none").blur_check_after is None
    assert QualityConfig(blur_check_after="").blur_check_after is None
    assert QualityConfig(blur_check_after=None).blur_check_after is None
    assert QualityConfig(blur_check_after="2005-01-01").blur_check_after == date(2005, 1, 1)
    with pytest.raises(ValidationError):
        QualityConfig(blur_check_after="01-01-2005")


def _make_blank_jpeg(tmp_path: Path, name: str) -> Path:
    from PIL import Image

    path = tmp_path / name
    # Solid flat image -> Laplacian variance is 0.0 (maximally blurry).
    Image.new("RGB", (400, 400), color=(128, 128, 128)).save(path, format="JPEG")
    return path


def test_blur_check_skipped_before_cutoff_and_applied_after(tmp_path: Path) -> None:
    img_path = _make_blank_jpeg(tmp_path, "flat.jpg")
    cfg = FaceMovieConfig(
        person=PersonConfig(name="Jennifer Aniston"),
        quality=QualityConfig(
            check_blur=True,
            blur_threshold=80.0,
            blur_check_after="2005-01-01",
            min_face_size_px=100,
            max_upscale_factor=5.0,
            check_visibility=False,
        ),
    )

    old_raw = ImageRaw(
        path=img_path,
        db_face_region=(50, 50, 250, 250),
        db_creation_date=datetime(2004, 12, 31, 12, 0, 0),
    )
    old_res = _check_single_image(
        old_raw,
        "jennifer aniston",
        target_eye_px=100.0,
        config=cfg,
        detector=_DummyDetector(),  # type: ignore[arg-type]
    )
    assert old_res["status"] == "candidate"
    assert old_res["blur_score"] is None

    new_raw = ImageRaw(
        path=img_path,
        db_face_region=(50, 50, 250, 250),
        db_creation_date=datetime(2005, 1, 1, 0, 0, 0),
    )
    new_res = _check_single_image(
        new_raw,
        "jennifer aniston",
        target_eye_px=100.0,
        config=cfg,
        detector=_DummyDetector(),  # type: ignore[arg-type]
    )
    assert new_res["status"] == "excluded"
    assert new_res["reason_code"] == "blur_failed"
