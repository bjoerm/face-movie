"""Per-photo pre-processing of the render stage: JPEG decode, EXIF upright, similarity warp onto the canvas.

This is the CPU-heavy part of rendering a face movie and it is order-independent, so it runs in worker
processes. The canvas accumulation that consumes these layers is sequential and stays in the caller, which
is why the layers are handed out in memory-bounded batches instead of all at once.
"""

from __future__ import annotations

import logging
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterator, List, Sequence

import cv2
import numpy as np
from tqdm import tqdm

from face_movie.check_images.check_images import decode_upright_rgb, resolve_cpu_workers
from face_movie.generate_video.framing import (
    apply_face_focus_desaturation,
    build_initial_canvas,
    expanded_photo_quad,
    render_debug_overlay,
    render_photo_layer,
)
from face_movie.pydantic_models.pydantic_models import FaceMovieConfig, ImageRefined

logger = logging.getLogger(__name__)

# A canvas-sized layer plus its mask is ~7.7 MB at 1200x1600, so a whole photo list cannot be prepared at once.
_BATCH_MEMORY_BUDGET = 384 * 1024 * 1024


@dataclass(frozen=True)
class LayerJob:
    """One photo's input for the layer preparation stage.

    Only the path, the four landmarks and the face region cross the process boundary; the worker reads the
    photo file itself, which is cheaper than pickling several megabytes of JPEG bytes through the pipe.
    """

    path: Path
    landmarks: dict[str, tuple[float, float]]
    face_region: tuple[int, int, int, int]
    index: int
    want_initial_canvas: bool = False
    debug_dir: Path | None = None
    image_bytes: bytes | None = None
    face_oval: list[tuple[float, float]] | None = None


@dataclass
class PhotoLayer:
    """Canvas-sized result of one photo's pre-processing."""

    layer: np.ndarray
    mask: np.ndarray
    quad: np.ndarray | None = None
    initial_canvas: np.ndarray | None = None


def _prepare_layer(job: LayerJob, config: FaceMovieConfig, target_width: int, target_height: int) -> PhotoLayer:
    """Decode one photo, undo its EXIF rotation, and warp it onto the output canvas."""
    rgb = decode_upright_rgb(job.image_bytes if job.image_bytes is not None else job.path.read_bytes())[0]

    matrix, layer, mask = render_photo_layer(
        rgb,
        job.landmarks,
        target_width=target_width,
        target_height=target_height,
        mode=config.framing.mode,
        focus_on_face=config.alignment.focus_on_face,
    )
    if config.framing.surround_saturation < 1.0 and job.face_oval:
        layer = apply_face_focus_desaturation(layer, job.face_oval, matrix, config.framing.surround_saturation)
    quad = expanded_photo_quad(matrix, rgb.shape[0], rgb.shape[1], config.framing.photo_border_width)
    initial_canvas = None
    if job.want_initial_canvas:
        initial_canvas = build_initial_canvas(rgb, target_width, target_height, config.framing.background)

    if job.debug_dir is not None:
        debug_image = render_debug_overlay(rgb, job.face_region, job.landmarks)
        cv2.imwrite(
            str(job.debug_dir / f"{job.index:04d}_{job.path.stem}_debug.png"),
            cv2.cvtColor(debug_image, cv2.COLOR_RGB2BGR),
        )

    return PhotoLayer(layer=layer, mask=mask, quad=quad, initial_canvas=initial_canvas)


def _init_layer_worker() -> None:
    """Pool initializer: keep library-internal threading from oversubscribing the cores."""
    cv2.setNumThreads(0)


def _layer_worker_task(payload: tuple[LayerJob, FaceMovieConfig, int, int]) -> PhotoLayer:
    """Run one photo's pre-processing inside a worker process."""
    job, config, target_width, target_height = payload
    return _prepare_layer(job, config, target_width, target_height)


def prepare_photo_layers(
    images: Sequence[ImageRefined],
    config: FaceMovieConfig,
    target_width: int,
    target_height: int,
    *,
    debug_dir: Path | None = None,
    initial_canvas_for: str = "stacked_first",
    show_progress: bool = True,
    progress_desc: str = "Preparing photo layers",
) -> Iterator[List[PhotoLayer]]:
    """
    Yield the accepted photos' canvas layers in chronological batches.

    ``initial_canvas_for`` decides for which photos the blurred/black canvas behind the first layer is built:
    ``"stacked_first"`` only for photo 0 (the canvas persists), ``"all"`` for every photo (used when photos are
    not stacked and the background is 'blurred'), ``"none"`` when a plain black canvas is cheap to build in the
    caller.
    """
    jobs: List[LayerJob] = []
    for idx, img in enumerate(images):
        if not img.landmarks:
            raise ValueError(f"Missing landmarks for accepted image: {img.path}")
        jobs.append(
            LayerJob(
                path=img.path,
                landmarks=img.landmarks,
                face_region=img.face_region,
                index=idx,
                want_initial_canvas=(
                    initial_canvas_for == "all" or (initial_canvas_for == "stacked_first" and idx == 0)
                ),
                debug_dir=debug_dir,
                face_oval=img.face_oval,
            )
        )

    workers = min(resolve_cpu_workers(config), max(1, len(jobs)))
    layer_bytes = max(1, target_width * target_height * 4)
    batch_size = max(workers, min(len(jobs), max(1, _BATCH_MEMORY_BUDGET // layer_bytes)))

    with tqdm(total=len(jobs), desc=progress_desc, unit="photo", disable=not show_progress) as bar:
        if workers <= 1:
            batch: List[PhotoLayer] = []
            for job, img in zip(jobs, images):
                # Only the in-process path may reuse the bytes the checking stage already attached; a worker
                # re-reads the file instead, which beats pickling megabytes through the process pipe.
                batch.append(_prepare_layer(replace(job, image_bytes=img.image), config, target_width, target_height))
                bar.update(1)
                if len(batch) >= batch_size:
                    yield batch
                    batch = []
            if batch:
                yield batch
            return

        start = 0
        executor = ProcessPoolExecutor(max_workers=workers, initializer=_init_layer_worker)
        try:
            for start in range(0, len(jobs), batch_size):
                chunk = jobs[start : start + batch_size]
                batch = [None] * len(chunk)  # type: ignore[list-item]
                futures = {
                    executor.submit(_layer_worker_task, (job, config, target_width, target_height)): i
                    for i, job in enumerate(chunk)
                }
                for future in as_completed(futures):
                    position = futures[future]
                    batch[position] = future.result()
                    bar.update(1)
                yield batch
        except BrokenProcessPool as exc:
            logger.warning("Parallel layer preparation failed (%s); falling back to a single process.", exc)
            batch = []
            for job, img in zip(jobs[start:], images[start:]):
                batch.append(_prepare_layer(replace(job, image_bytes=img.image), config, target_width, target_height))
                bar.update(1)
                if len(batch) >= batch_size:
                    yield batch
                    batch = []
            if batch:
                yield batch
        finally:
            executor.shutdown(cancel_futures=True)
