"""MVP video generation with chronological sorting and crossfade transitions."""

from __future__ import annotations

import re
import time
from datetime import date, datetime
from pathlib import Path
from typing import List

import cv2
import numpy as np
from moviepy import VideoClip
from tqdm import tqdm

from face_movie.check_images.check_images import resolve_cpu_workers
from face_movie.generate_video.framing import (
    render_frame_from_layer,
    render_stacked_frame,
)
from face_movie.generate_video.layers import prepare_photo_layers
from face_movie.generate_video.timeline import TimelineOverlay
from face_movie.pydantic_models.pydantic_models import FaceMovieConfig, ImageRefined


def sort_images_chronologically(images: List[ImageRefined]) -> List[ImageRefined]:
    """
    Sort images chronologically by creation_date, using filename as a reproducible fallback
    for images without a creation_date.
    """
    return sorted(
        images,
        key=lambda img: (
            0 if img.creation_date is not None else 1,
            img.creation_date if img.creation_date is not None else datetime.max,
            img.path.name.lower(),
            str(img.path).lower(),
        ),
    )


def compute_total_video_duration(
    num_images: int,
    seconds_per_photo: float,
    transition: str,
    transition_seconds: float,
) -> float:
    """
    Compute total video duration where seconds_per_photo is the full display time per photo
    and transition_seconds is added between consecutive photos.
    """
    if num_images <= 0:
        return 0.0
    if num_images == 1 or transition != "crossfade" or transition_seconds <= 0.0:
        return num_images * seconds_per_photo
    return num_images * seconds_per_photo + (num_images - 1) * transition_seconds


def first_name(person_name: str) -> str:
    """Return the given name of a face tag ("Jennifer Aniston" -> "Jennifer")."""
    tokens = person_name.split()
    return tokens[0] if tokens else ""


def _sanitize_file_component(component: str) -> str:
    """Replace characters a Windows file name cannot carry with a space and collapse the whitespace."""
    cleaned = re.sub(r'[<>:"/\\|?*\u0000-\u001f]', " ", component)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip(" .")


def build_video_filename(
    person_name: str,
    duration_seconds: float,
    num_images: int,
    run_date: date | None = None,
) -> str:
    """
    Build the output file name '<YYYYMMDD> - <first name> (<x>sec, <n>pics) - Face Movie.mp4'.

    The date is the run date - a face movie spans many capture years, so no single photo
    date describes it - <x> is the video length in whole seconds (75.4 s -> '75sec'),
    and <n> is the number of accepted images rendered into the video.
    """
    day = (run_date or date.today()).strftime("%Y%m%d")
    first = _sanitize_file_component(first_name(person_name))
    parts = [day, first] if first else [day]
    seconds = int(round(max(duration_seconds, 0.0)))
    count = max(num_images, 0)
    return f"{' - '.join(parts)} ({seconds}sec, {count}pics) - Face Movie.mp4"


def resolve_unique_output_path(path: Path) -> Path:
    """Return 'path' if unused, otherwise append '-1', '-2', ... before the suffix."""
    if not path.exists():
        return path
    counter = 1
    while True:
        candidate = path.with_name(f"{path.stem}-{counter}{path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def _black_canvas(target_width: int, target_height: int) -> np.ndarray:
    """Empty canvas used when the framing config asks for a black background."""
    return np.zeros((target_height, target_width, 3), dtype=np.uint8)


def create_face_movie(
    images: List[ImageRefined],
    config: FaceMovieConfig,
    output_path: Path | None = None,
    show_progress: bool = True,
    timings: dict[str, float] | None = None,
) -> Path | None:
    """
    Align accepted images and render an MP4 video with chronological sorting and crossfades.
    Returns the output path if a video was created, or None if no images were provided.
    Without an explicit 'output_path' the file name is derived from the person name and
    the video duration inside 'config.paths.output_dir'.

    The stage is split into three reported sub-steps: the per-photo pre-processing (decode, EXIF upright,
    rotate/scale onto the canvas) runs in worker processes, the canvas accumulation runs sequentially in the
    caller, and the encoding runs in ffmpeg.
    """
    if not images:
        print("No accepted images to generate video.")
        return None

    sorted_images = sort_images_chronologically(images)

    tw = config.video.width
    th = config.video.height
    border_width = config.framing.photo_border_width
    stack_previous = config.framing.stack_previous_photos

    save_aligned = config.alignment.save_aligned_images
    save_debug = config.alignment.save_debug_images
    debug_dir: Path | None = None
    if save_aligned or save_debug:
        config.alignment.aligned_images_dir.mkdir(parents=True, exist_ok=True)
    if save_debug:
        debug_dir = config.alignment.aligned_images_dir / "debug"
        debug_dir.mkdir(parents=True, exist_ok=True)

    workers = resolve_cpu_workers(config)
    print(f"  [1/3] Preparing photo layers (decode, EXIF upright, rotate/scale onto the canvas) on {workers} worker process(es)...")
    print(f"  [2/3] Compositing the {'stacked' if stack_previous else 'fresh'} canvas photo by photo (consumes the layers as they arrive)...")

    aligned_frames: List[np.ndarray] = []
    canvas: np.ndarray | None = None
    composite_s = 0.0

    # 'initial_canvas_for' decides for which photos the canvas behind the layer is built from the photo itself:
    # only photo 0 when the canvas persists, every photo for a non-stacked 'blurred' background, otherwise never.
    canvas_mode = "stacked_first" if stack_previous else ("all" if config.framing.background == "blurred" else "none")
    loop_t0 = time.perf_counter()
    with tqdm(total=len(sorted_images), desc="Compositing canvas", unit="photo", disable=not show_progress) as comp_bar:
        for batch in prepare_photo_layers(
            sorted_images,
            config,
            tw,
            th,
            debug_dir=debug_dir,
            initial_canvas_for=canvas_mode,
            show_progress=show_progress,
        ):
            for prepared in batch:
                step_t0 = time.perf_counter()
                if stack_previous:
                    if canvas is None:
                        canvas = prepared.initial_canvas if prepared.initial_canvas is not None else _black_canvas(tw, th)
                    frame, canvas = render_stacked_frame(
                        canvas,
                        prepared.layer,
                        prepared.mask,
                        prepared.quad,
                        border_width=border_width,
                        background_dim=config.framing.background_dim,
                    )
                else:
                    base = prepared.initial_canvas if prepared.initial_canvas is not None else _black_canvas(tw, th)
                    frame = render_frame_from_layer(base, prepared.layer, prepared.mask, prepared.quad, border_width)
                composite_s += time.perf_counter() - step_t0

                aligned_frames.append(frame)

                if save_aligned:
                    out_img = config.alignment.aligned_images_dir / f"{comp_bar.n:04d}_{sorted_images[comp_bar.n].path.stem}.png"
                    cv2.imwrite(str(out_img), cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))

                comp_bar.update(1)

    layer_s = time.perf_counter() - loop_t0 - composite_s

    hold = config.video.seconds_per_photo
    fade = config.video.transition_seconds if config.video.transition == "crossfade" else 0.0
    total_duration = compute_total_video_duration(len(aligned_frames), hold, config.video.transition, fade)
    cycle = hold + fade

    # The timeline is driven by the capture dates resolved in the checking stage; 'sorted_images'
    # is index-aligned with 'aligned_frames', so positions[i] belongs to aligned_frames[i].
    timeline: TimelineOverlay | None = None
    timeline_positions: list[float] = []
    if config.timeline.enabled:
        timeline = TimelineOverlay(config.timeline, tw, th, [img.creation_date for img in sorted_images])
        timeline_positions = timeline.positions()

    # The duration is only known here, which is where the derived file name is built.
    if output_path is not None:
        target_output = output_path
    else:
        person_label = config.person.name if isinstance(config.person.name, str) else config.person.target_names()[0]
        target_output = resolve_unique_output_path(
            config.paths.output_dir / build_video_filename(person_label, total_duration, len(aligned_frames))
        )

    # The timeline burns a marker into a frame, which is expensive, so the frame that a photo is displayed
    # with is burned once and reused for every hold frame. Only the crossfade frames blend two raw aligned
    # frames and burn the marker at the interpolated position.
    _display_cache: tuple[int, np.ndarray] | None = None

    def display_frame(idx: int) -> np.ndarray:
        nonlocal _display_cache
        if timeline is None:
            return aligned_frames[idx]
        if _display_cache is not None and _display_cache[0] == idx:
            return _display_cache[1]
        frame = aligned_frames[idx].copy()
        timeline.apply(frame, timeline_positions[idx])
        _display_cache = (idx, frame)
        return frame

    def make_frame(t: float) -> np.ndarray:
        if len(aligned_frames) == 1 or fade <= 0.0:
            idx = min(int(t / hold), len(aligned_frames) - 1) if hold > 0 else 0
            return display_frame(idx)

        idx = min(int(t / cycle), len(aligned_frames) - 1)
        local_t = t - idx * cycle
        if local_t <= hold or idx == len(aligned_frames) - 1:
            return display_frame(idx)

        alpha = min(max((local_t - hold) / fade, 0.0), 1.0)
        frame = cv2.addWeighted(aligned_frames[idx], 1.0 - alpha, aligned_frames[idx + 1], alpha, 0.0)
        if timeline is not None:
            # Slide the marker across the crossfade so it follows real time instead of jumping.
            timeline.apply(frame, timeline_positions[idx] + (timeline_positions[idx + 1] - timeline_positions[idx]) * alpha)
        return frame

    target_output.parent.mkdir(parents=True, exist_ok=True)
    clip = VideoClip(make_frame, duration=total_duration)
    print(f"  [3/3] Encoding {total_duration:.2f}s @ {config.video.fps} fps with '{config.video.codec}' (preset '{config.video.encode_preset}')...")
    encode_t0 = time.perf_counter()
    try:
        clip.write_videofile(
            str(target_output),
            fps=config.video.fps,
            codec=config.video.codec,
            audio=False,
            preset=config.video.encode_preset,
            ffmpeg_params=["-pix_fmt", "yuv420p"],
            logger="bar" if show_progress else None,
        )
    except Exception as exc:
        raise RuntimeError(f"Failed to encode video '{target_output}' with codec '{config.video.codec}': {exc}") from exc
    finally:
        clip.close()

    encode_s = time.perf_counter() - encode_t0
    if timings is not None:
        timings["layers"] = layer_s
        timings["canvas"] = composite_s
        timings["encode"] = encode_s
    print(
        f"  Render timings: layers {layer_s:.1f}s | canvas {composite_s:.1f}s | encode {encode_s:.1f}s | total {time.perf_counter() - loop_t0:.1f}s"
    )

    return target_output
