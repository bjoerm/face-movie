"""End-to-end integration tests using the sample images in tests/sample_images/."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import List

import cv2
import numpy as np
import pytest

from face_movie.check_images.check_images import check_and_process_images
from face_movie.check_images.landmarks import LandmarkDetector
from face_movie.generate_video.generate_video import (
    compute_total_video_duration,
    create_face_movie,
    sort_images_chronologically,
)
from face_movie.generate_video.layers import PhotoLayer, prepare_photo_layers
from face_movie.pydantic_models.pydantic_models import FaceMovieConfig, FramingConfig, PathsConfig, PerformanceConfig, PersonConfig, QualityConfig
from face_movie.read_images.read_images import read_images_from_folder

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_IMAGES_DIR = Path(__file__).resolve().parent / "sample_images"
MODEL_PATH = PROJECT_ROOT / "models" / "face_landmarker.task"


@pytest.fixture(scope="module")
def sample_landmark_detector():
    if not MODEL_PATH.is_file():
        pytest.skip("MediaPipe face_landmarker.task model not present")
    with LandmarkDetector(MODEL_PATH) as detector:
        yield detector


def test_end_to_end_pipeline_with_sample_images(tmp_path: Path, sample_landmark_detector: LandmarkDetector):
    """
    Test full pipeline on the 9 sample images in tests/sample_images/ for 'Jennifer Aniston'
    with strict default QA thresholds.
    """
    assert SAMPLE_IMAGES_DIR.exists(), "tests/sample_images directory not found"
    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=SAMPLE_IMAGES_DIR, output_dir=tmp_path, recursive=False),
        person=PersonConfig(name="Jennifer Aniston"),
    )
    cfg.alignment.landmark_model_path = MODEL_PATH

    images_raw = read_images_from_folder(cfg.paths.input_dir, recursive=False, show_progress=False)
    assert len(images_raw) == 11

    result = check_and_process_images(images_raw, cfg, landmark_detector=sample_landmark_detector, show_progress=False)

    # 7 Jennifer Aniston images match; 2 Matt LeBlanc + 2 without-face-region images -> person_not_found
    assert result.summary.person_matched == 7
    assert result.summary.accepted == 2
    assert result.summary.excluded_by_reason == {
        "face_too_small": 2,
        "person_not_found": 4,
        "upscale_exceeded": 3,
    }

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


def test_stacked_background_and_border_in_rendered_frames(tmp_path: Path, sample_landmark_detector: LandmarkDetector):
    """With stacking enabled, later frames keep earlier photos and every photo gets a white frame."""
    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=SAMPLE_IMAGES_DIR, output_dir=tmp_path, recursive=False),
        person=PersonConfig(name="Jennifer Aniston"),
        quality=QualityConfig(min_face_size_px=100, max_upscale_factor=3.0),
        framing=FramingConfig(mode="preserve", background="black", stack_previous_photos=True, background_dim=0.75, photo_border_width=4),
    )
    cfg.alignment.landmark_model_path = MODEL_PATH
    cfg.video.width = 640
    cfg.video.height = 360
    cfg.alignment.save_aligned_images = True
    cfg.alignment.aligned_images_dir = tmp_path / "aligned"

    images_raw = read_images_from_folder(cfg.paths.input_dir, recursive=False, show_progress=False)
    result = check_and_process_images(images_raw, cfg, landmark_detector=sample_landmark_detector, show_progress=False)
    ordered = sort_images_chronologically(result.accepted)
    assert len(ordered) >= 2

    assert create_face_movie(ordered, cfg) is not None

    saved = sorted((tmp_path / "aligned").glob("*.png"))
    assert len(saved) == len(ordered)

    first = cv2.imread(str(saved[0]))
    second = cv2.imread(str(saved[1]))

    # White frame pixels exist in both frames (BGR order from OpenCV).
    for frame in (first, second):
        white = np.all(frame >= 250, axis=2)
        assert white.sum() > 0, "expected a white photo border"

    # Border pixels of photo 1 stay visible (dimmed to ~0.75) in frame 2 outside photo 2's area.
    first_border = np.all(first >= 250, axis=2)
    dimmed = np.all(np.abs(second.astype(np.int16) - 191) <= 12, axis=2)
    assert (first_border & dimmed).sum() > 0, "expected photo 1's border to remain in the stacked background"


def test_jennifer_aniston_all_seven_images_chronological(tmp_path: Path, sample_landmark_detector: LandmarkDetector):
    """
    With relaxed resolution/upscale thresholds, all 7 Jennifer Aniston sample images
    (including multi-person photos) are accepted, sorted 2008..2013, and rendered.
    """
    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=SAMPLE_IMAGES_DIR, output_dir=tmp_path, recursive=False),
        person=PersonConfig(name="Jennifer Aniston"),
        quality=QualityConfig(min_face_size_px=100, max_upscale_factor=3.0),
    )
    cfg.alignment.landmark_model_path = MODEL_PATH
    cfg.video.width = 640
    cfg.video.height = 360

    images_raw = read_images_from_folder(cfg.paths.input_dir, recursive=False, show_progress=False)
    result = check_and_process_images(images_raw, cfg, landmark_detector=sample_landmark_detector, show_progress=False)

    assert result.summary.accepted == 7
    assert result.summary.excluded_by_reason == {"person_not_found": 4}
    excluded_names = {ex.path.name for ex in result.excluded}
    assert "wiki_jennifer_aniston_2008_without_face_region.jpg" in excluded_names
    assert "wiki_jennifer_aniston_2011_two_persons_without_face_region.jpg" in excluded_names

    ordered = sort_images_chronologically(result.accepted)
    assert [img.creation_date.year for img in ordered] == [2008, 2009, 2010, 2011, 2011, 2012, 2013]

    out_video = create_face_movie(ordered, cfg)
    assert out_video is not None and out_video.is_file() and out_video.stat().st_size > 0


def test_rendered_video_uses_generated_file_name(tmp_path: Path, sample_landmark_detector: LandmarkDetector):
    """Without an explicit output_path the MP4 lands in output_dir under '<YYYYMMDD> - Jennifer (<x>sec, <n>pics) - Face Movie.mp4'."""
    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=SAMPLE_IMAGES_DIR, output_dir=tmp_path / "out", recursive=False),
        person=PersonConfig(name="Jennifer Aniston"),
        quality=QualityConfig(min_face_size_px=100, max_upscale_factor=3.0),
    )
    cfg.alignment.landmark_model_path = MODEL_PATH
    cfg.video.width = 640
    cfg.video.height = 360
    cfg.video.seconds_per_photo = 1.0
    cfg.video.transition = "none"
    cfg.video.transition_seconds = 0.0

    images_raw = read_images_from_folder(cfg.paths.input_dir, recursive=False, show_progress=False)
    result = check_and_process_images(images_raw, cfg, landmark_detector=sample_landmark_detector, show_progress=False)
    assert len(result.accepted) == 7

    produced = create_face_movie(result.accepted, cfg)
    assert produced is not None

    # 7 photos x 1.0 s, no crossfade -> 7 seconds; the date is the run date.
    assert produced.parent == tmp_path / "out"
    assert produced.name == f"{date.today():%Y%m%d} - Jennifer (7sec, 7pics) - Face Movie.mp4"
    assert produced.is_file() and produced.stat().st_size > 0


def test_timeline_band_is_rendered_into_the_video(tmp_path: Path, sample_landmark_detector: LandmarkDetector):
    """With the timeline enabled the bottom band darkens the frame and the progress colour shows up."""
    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=SAMPLE_IMAGES_DIR, output_dir=tmp_path, recursive=False),
        person=PersonConfig(name="Jennifer Aniston"),
    )
    cfg.alignment.landmark_model_path = MODEL_PATH
    cfg.video.width = 640
    cfg.video.height = 360
    cfg.video.transition = "none"
    cfg.video.seconds_per_photo = 1.0
    cfg.timeline.progress_color = "#ff00ff"

    images_raw = read_images_from_folder(cfg.paths.input_dir, recursive=False, show_progress=False)
    result = check_and_process_images(images_raw, cfg, landmark_detector=sample_landmark_detector, show_progress=False)
    ordered = sort_images_chronologically(result.accepted)
    assert len(ordered) >= 2

    with_timeline = tmp_path / "with_timeline.mp4"
    assert create_face_movie(ordered, cfg, output_path=with_timeline) == with_timeline

    cfg.timeline.enabled = False
    without_timeline = tmp_path / "without_timeline.mp4"
    assert create_face_movie(ordered, cfg, output_path=without_timeline) == without_timeline

    def read_frames(path: Path) -> list[np.ndarray]:
        cap = cv2.VideoCapture(str(path))
        try:
            frames = []
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                frames.append(frame)
        finally:
            cap.release()
        return frames

    on = read_frames(with_timeline)
    off = read_frames(without_timeline)
    assert len(on) == len(off) > 0

    # Magenta is not part of the sample photos, so it can only come from the progress bar.
    magenta = np.array([255, 0, 255], dtype=np.int16)
    def count_magenta(frames: list[np.ndarray]) -> int:
        total = 0
        for frame in frames:
            mask = np.all(np.abs(frame.astype(np.int16) - magenta) <= 40, axis=2)
            total += int(mask.sum())
        return total

    assert count_magenta(on) > 0, "expected the progress bar in the timeline render"
    assert count_magenta(off) == 0, "the progress colour must not appear when the timeline is off"

    # The band changes the bottom edge of the frame and nothing else.
    last_on = on[-1].astype(np.int16)
    last_off = off[-1].astype(np.int16)
    diff = np.abs(last_on - last_off)
    assert diff[-60:, :, :].mean() > 5.0, "expected the band to change the bottom edge"
    assert diff[:-60, :, :].max() <= 8, "the timeline must not alter the rest of the frame"


def test_single_worker_creates_its_own_detector(tmp_path: Path, sample_landmark_detector: LandmarkDetector):
    """cpu_workers=1 must stay in-process and still build its own detector when none is injected."""
    images_raw = read_images_from_folder(SAMPLE_IMAGES_DIR, recursive=False, show_progress=False)
    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=SAMPLE_IMAGES_DIR, output_dir=tmp_path, recursive=False),
        person=PersonConfig(name="Jennifer Aniston"),
        quality=QualityConfig(min_face_size_px=100, max_upscale_factor=3.0),
        performance=PerformanceConfig(cpu_workers=1),
    )
    cfg.alignment.landmark_model_path = MODEL_PATH

    result = check_and_process_images(images_raw, cfg, show_progress=False)
    assert result.summary.accepted == 7
    assert result.summary.excluded_by_reason == {"person_not_found": 4}


def test_parallel_layer_preparation_matches_serial(tmp_path: Path, sample_landmark_detector: LandmarkDetector):
    """Worker processes must produce the same layers, masks, quads and canvases as the in-process path."""
    images_raw = read_images_from_folder(SAMPLE_IMAGES_DIR, recursive=False, show_progress=False)
    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=SAMPLE_IMAGES_DIR, output_dir=tmp_path, recursive=False),
        person=PersonConfig(name="Jennifer Aniston"),
        quality=QualityConfig(min_face_size_px=100, max_upscale_factor=3.0),
        framing=FramingConfig(mode="preserve", background="blurred", stack_previous_photos=True, background_dim=0.75, photo_border_width=6),
        performance=PerformanceConfig(cpu_workers=1),
    )
    cfg.alignment.landmark_model_path = MODEL_PATH

    result = check_and_process_images(images_raw, cfg, landmark_detector=sample_landmark_detector, show_progress=False)
    ordered = sort_images_chronologically(result.accepted)
    assert len(ordered) >= 2

    def prepare(cpu_workers: int) -> List[PhotoLayer]:
        stage_cfg = cfg.model_copy(update={"performance": PerformanceConfig(cpu_workers=cpu_workers)})
        return [
            layer
            for batch in prepare_photo_layers(ordered, stage_cfg, 640, 360, initial_canvas_for="all", show_progress=False)
            for layer in batch
        ]

    serial = prepare(1)
    parallel = prepare(3)

    assert len(serial) == len(parallel) == len(ordered)
    for a, b in zip(serial, parallel):
        assert np.array_equal(a.layer, b.layer)
        assert np.array_equal(a.mask, b.mask)
        assert np.array_equal(a.quad, b.quad)
        assert a.initial_canvas is not None and b.initial_canvas is not None
        assert np.array_equal(a.initial_canvas, b.initial_canvas)

    debug_dir = tmp_path / "layer_debug"
    debug_dir.mkdir()
    prepared = [
        layer
        for batch in prepare_photo_layers(ordered, cfg, 640, 360, debug_dir=debug_dir, initial_canvas_for="none", show_progress=False)
        for layer in batch
    ]
    assert len(prepared) == len(ordered)
    assert sorted(p.name for p in debug_dir.glob("*.png")) == sorted(f"{i:04d}_{img.path.stem}_debug.png" for i, img in enumerate(ordered))


def test_parallel_checking_matches_serial(tmp_path: Path, sample_landmark_detector: LandmarkDetector):
    """
    The process-pool path must yield the same accepted/excluded images, reasons,
    and landmarks as the in-process path.
    """
    images_raw = read_images_from_folder(SAMPLE_IMAGES_DIR, recursive=False, show_progress=False)
    cfg = FaceMovieConfig(
        paths=PathsConfig(input_dir=SAMPLE_IMAGES_DIR, output_dir=tmp_path, recursive=False),
        person=PersonConfig(name="Jennifer Aniston"),
        quality=QualityConfig(min_face_size_px=100, max_upscale_factor=3.0),
    )
    cfg.alignment.landmark_model_path = MODEL_PATH

    serial = check_and_process_images(images_raw, cfg, landmark_detector=sample_landmark_detector, show_progress=False)

    par_cfg = cfg.model_copy(update={"performance": PerformanceConfig(cpu_workers=3)})
    parallel = check_and_process_images(images_raw, par_cfg, show_progress=False)

    assert parallel.summary == serial.summary
    assert [x.path for x in parallel.accepted] == [x.path for x in serial.accepted]
    assert [(e.path, e.reason_code) for e in parallel.excluded] == [(e.path, e.reason_code) for e in serial.excluded]
    assert [x.landmarks for x in parallel.accepted] == [x.landmarks for x in serial.accepted]
    assert [x.qa_details for x in parallel.accepted] == [x.qa_details for x in serial.accepted]
