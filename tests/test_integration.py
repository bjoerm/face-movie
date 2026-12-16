"""End-to-end integration tests using the repository's sample images and config.toml."""

from __future__ import annotations

from pathlib import Path

import cv2
import pytest

from face_movie.check_images.check_images import check_and_process_images
from face_movie.generate_video.generate_video import compute_total_video_duration, create_face_movie
from face_movie.main import load_config
from face_movie.read_images.read_images import read_images_from_folder

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.toml"
MODEL_PATH = PROJECT_ROOT / "models" / "face_landmarker.task"


@pytest.mark.skipif(not MODEL_PATH.is_file(), reason="MediaPipe face_landmarker.task model not present")
def test_end_to_end_pipeline_with_sample_images(tmp_path: Path):
    """
    Test full pipeline from config.toml -> digiKam XMP filtering -> MediaPipe landmarks -> QA -> MP4.
    """
    assert CONFIG_PATH.exists(), "config.toml not found"
    cfg = load_config(CONFIG_PATH)

    images_raw = read_images_from_folder(cfg.paths.input_dir, recursive=cfg.paths.recursive)
    assert len(images_raw) > 0

    result = check_and_process_images(images_raw, cfg)

    # With default strict QA (min_face_size_px=180, max_upscale_factor=1.25),
    # 2009 and 2010 pass, while Matt LeBlanc & 'Without face regions' are excluded.
    assert result.summary.person_matched == 7
    assert result.summary.accepted >= 2
    assert any(ex.reason_code == "person_not_found" for ex in result.excluded)

    # Use smaller test resolution for fast CI video encoding while keeping timing defaults
    cfg.video.width = 640
    cfg.video.height = 360
    cfg.alignment.save_aligned_images = True
    cfg.alignment.aligned_images_dir = tmp_path / "aligned"

    out_video = tmp_path / "face_movie_test.mp4"
    produced = create_face_movie(result.accepted, cfg, output_path=out_video)
    assert produced == out_video
    assert out_video.is_file() and out_video.stat().st_size > 0

    # Verify video properties via OpenCV
    cap = cv2.VideoCapture(str(out_video))
    try:
        assert cap.isOpened()
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    finally:
        cap.release()

    expected_duration = compute_total_video_duration(
        len(result.accepted),
        cfg.video.seconds_per_photo,
        cfg.video.transition,
        cfg.video.transition_seconds,
    )
    expected_frames = round(expected_duration * cfg.video.fps)

    assert width == 640
    assert height == 360
    assert abs(fps - cfg.video.fps) < 0.5
    assert abs(frame_count - expected_frames) <= 2

    # Check single-image & zero-image edge cases
    assert create_face_movie([], cfg, output_path=tmp_path / "empty.mp4") is None

    single_video = tmp_path / "single.mp4"
    assert create_face_movie(result.accepted[:1], cfg, output_path=single_video) == single_video
    assert single_video.is_file() and single_video.stat().st_size > 0
