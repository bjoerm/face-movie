"""Tests for quality.sampling_seed in quarter sampling."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from face_movie.check_images.check_images import _QuarterSampler
from face_movie.pydantic_models.pydantic_models import FaceMovieConfig, ImageRaw, PersonConfig, QualityConfig


def _sample_images(count: int = 30) -> list[ImageRaw]:
    return [
        ImageRaw(
            path=Path(f"img_{i:03d}.jpg"),
            db_creation_date=datetime(2020, 2, 1 + (i % 28), 12, 0, 0),
            db_rating=0,
        )
        for i in range(count)
    ]


def test_sampling_seed_validation() -> None:
    assert QualityConfig().sampling_seed is None
    assert QualityConfig(sampling_seed="random").sampling_seed is None
    assert QualityConfig(sampling_seed="none").sampling_seed is None
    assert QualityConfig(sampling_seed="").sampling_seed is None
    assert QualityConfig(sampling_seed=None).sampling_seed is None
    assert QualityConfig(sampling_seed=42).sampling_seed == 42


def test_fixed_seed_is_reproducible() -> None:
    images = _sample_images()
    cfg = FaceMovieConfig(
        person=PersonConfig(name="Jennifer Aniston"),
        quality=QualityConfig(max_images_per_same_quarter=5, sampling_seed=123),
    )
    first = [img.path for img in _QuarterSampler(images, cfg).next_batch()]
    second = [img.path for img in _QuarterSampler(images, cfg).next_batch()]
    assert first == second


def test_default_random_seed_varies_across_runs() -> None:
    images = _sample_images()
    cfg = FaceMovieConfig(
        person=PersonConfig(name="Jennifer Aniston"),
        quality=QualityConfig(max_images_per_same_quarter=5, sampling_seed=None),
    )
    draws = {tuple(img.path for img in _QuarterSampler(images, cfg).next_batch()) for _ in range(5)}
    assert len(draws) > 1
