"""MVP video generation with chronological sorting and crossfade transitions."""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from typing import List

import cv2
import numpy as np
from moviepy import VideoClip

from face_movie.check_images.check_images import decode_upright_rgb
from face_movie.generate_video.framing import (
    build_initial_canvas,
    expanded_photo_quad,
    render_aligned_frame,
    render_photo_layer,
    render_stacked_frame,
    render_debug_overlay,
)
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


def build_video_filename(person_name: str, duration_seconds: float, run_date: date | None = None) -> str:
    """
    Build the output file name '<YYYYMMDD> - <first name> (<x>sec) Face Movie.mp4'.

    The date is the run date - a face movie spans many capture years, so no single photo
    date describes it - and <x> is the video length in whole seconds (75.4 s -> '75sec').
    """
    day = (run_date or date.today()).strftime("%Y%m%d")
    first = _sanitize_file_component(first_name(person_name))
    parts = [day, first] if first else [day]
    seconds = int(round(max(duration_seconds, 0.0)))
    return f"{' - '.join(parts)} ({seconds}sec) Face Movie.mp4"


def create_face_movie(images: List[ImageRefined], config: FaceMovieConfig, output_path: Path | None = None) -> Path | None:
    """
    Align accepted images and render an MP4 video with chronological sorting and crossfades.
    Returns the output path if a video was created, or None if no images were provided.
    Without an explicit 'output_path' the file name is derived from the person name and
    the video duration inside 'config.paths.output_dir'.
    """
    if not images:
        print("No accepted images to generate video.")
        return None

    sorted_images = sort_images_chronologically(images)

    tw = config.video.width
    th = config.video.height
    aligned_frames: List[np.ndarray] = []

    save_aligned = config.alignment.save_aligned_images
    save_debug = config.alignment.save_debug_images
    if save_aligned or save_debug:
        config.alignment.aligned_images_dir.mkdir(parents=True, exist_ok=True)
    if save_debug:
        (config.alignment.aligned_images_dir / "debug").mkdir(parents=True, exist_ok=True)

    stack_previous = config.framing.stack_previous_photos
    border_width = config.framing.photo_border_width
    canvas: np.ndarray | None = None

    for idx, img in enumerate(sorted_images):
        rgb, _, _, _, _ = decode_upright_rgb(img.load_bytes())
        if not img.landmarks:
            raise ValueError(f"Missing landmarks for accepted image: {img.path}")

        if stack_previous:
            matrix, layer, mask = render_photo_layer(
                rgb,
                img.landmarks,
                target_width=tw,
                target_height=th,
                mode=config.framing.mode,
                face_margin=config.alignment.face_margin,
            )
            quad = expanded_photo_quad(matrix, rgb.shape[0], rgb.shape[1], border_width) if border_width > 0 else None
            if canvas is None:
                canvas = build_initial_canvas(rgb, tw, th, config.framing.background)
            frame, canvas = render_stacked_frame(
                canvas,
                layer,
                mask,
                quad,
                border_width=border_width,
                background_dim=config.framing.background_dim,
            )
        else:
            frame = render_aligned_frame(
                rgb,
                img.landmarks,
                target_width=tw,
                target_height=th,
                mode=config.framing.mode,
                background=config.framing.background,
                face_margin=config.alignment.face_margin,
                border_width=border_width,
            )
        aligned_frames.append(frame)

        if save_aligned:
            out_img = config.alignment.aligned_images_dir / f"{idx:04d}_{img.path.stem}.png"
            cv2.imwrite(str(out_img), cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))

        if save_debug:
            dbg = render_debug_overlay(rgb, img.face_region, img.landmarks)
            out_dbg = config.alignment.aligned_images_dir / "debug" / f"{idx:04d}_{img.path.stem}_debug.png"
            cv2.imwrite(str(out_dbg), cv2.cvtColor(dbg, cv2.COLOR_RGB2BGR))

    hold = config.video.seconds_per_photo
    fade = config.video.transition_seconds if config.video.transition == "crossfade" else 0.0
    total_duration = compute_total_video_duration(len(aligned_frames), hold, config.video.transition, fade)
    cycle = hold + fade

    # The duration is only known here, which is where the derived file name is built.
    target_output = output_path or (config.paths.output_dir / build_video_filename(config.person.name, total_duration))

    def make_frame(t: float) -> np.ndarray:
        if len(aligned_frames) == 1 or fade <= 0.0:
            idx = min(int(t / hold), len(aligned_frames) - 1) if hold > 0 else 0
            return aligned_frames[idx]

        idx = min(int(t / cycle), len(aligned_frames) - 1)
        local_t = t - idx * cycle
        if local_t <= hold or idx == len(aligned_frames) - 1:
            return aligned_frames[idx]

        alpha = min(max((local_t - hold) / fade, 0.0), 1.0)
        f1 = aligned_frames[idx].astype(np.float32)
        f2 = aligned_frames[idx + 1].astype(np.float32)
        return np.clip((1.0 - alpha) * f1 + alpha * f2, 0, 255).astype(np.uint8)

    target_output.parent.mkdir(parents=True, exist_ok=True)
    clip = VideoClip(make_frame, duration=total_duration)
    try:
        clip.write_videofile(
            str(target_output),
            fps=config.video.fps,
            codec=config.video.codec,
            audio=False,
            preset="medium",
            ffmpeg_params=["-pix_fmt", "yuv420p"],
            logger=None,
        )
    except Exception as exc:
        raise RuntimeError(f"Failed to encode video '{target_output}' with codec '{config.video.codec}': {exc}") from exc
    finally:
        clip.close()

    return target_output
