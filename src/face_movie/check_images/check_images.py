"""Image validation, digiKam person filtering, landmark detection, and QA checks."""

from __future__ import annotations

import io
import logging
import os
import random
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, List, Literal

import cv2
import numpy as np
from PIL import Image, ImageOps
from tqdm import tqdm

from face_movie.check_images.landmarks import FaceLandmarksResult, LandmarkDetector, ensure_landmark_model
from face_movie.generate_video.framing import compute_reference_eye_distance
from face_movie.pydantic_models.pydantic_models import (
    ExcludedImage,
    FaceMovieConfig,
    ImageRaw,
    ImageRefined,
)
from face_movie.read_images.metadata import (
    collect_face_regions,
    extract_creation_date,
    extract_embedded_xmp,
    map_region_to_upright_pixels,
    normalize_person_name,
)

logger = logging.getLogger(__name__)

# LandmarkDetector instance owned by the current worker process (spawn workers each build their own).
_WORKER_DETECTOR: LandmarkDetector | None = None


@dataclass
class CheckSummary:
    """Structured summary of image filtering and QA."""

    total_found: int
    person_matched: int
    accepted: int
    excluded_by_reason: dict[str, int]
    missing_date_count: int


@dataclass
class CheckResult:
    """Result of check_and_process_images."""

    accepted: List[ImageRefined]
    excluded: List[ExcludedImage]
    summary: CheckSummary


def decode_upright_rgb(image_bytes: bytes) -> tuple[np.ndarray, tuple[int, int], tuple[int, int], int, Image.Image]:
    """
    Decode image bytes, apply EXIF orientation, and return:
    (rgb_array, raw_size, upright_size, exif_orientation, original_pil_image).
    """
    pil_image = Image.open(io.BytesIO(image_bytes))
    pil_image.load()
    raw_size = pil_image.size
    exif = pil_image.getexif()
    orientation = int(exif.get(274, 1)) if exif else 1
    upright_pil = ImageOps.exif_transpose(pil_image).convert("RGB")
    upright_size = upright_pil.size
    rgb = np.asarray(upright_pil)
    return rgb, raw_size, upright_size, orientation, pil_image


def compute_face_blur_score(rgb_image: np.ndarray, face_region: tuple[int, int, int, int]) -> float:
    """Compute Laplacian variance inside the face region as a sharpness metric."""
    fx, fy, fw, fh = face_region
    crop = rgb_image[fy : fy + fh, fx : fx + fw]
    if crop.size == 0:
        return 0.0
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def compute_image_fingerprint(rgb_image: np.ndarray, size: int = 32) -> np.ndarray:
    """Compute a zero-mean L2-normalized grayscale thumbnail vector for near-duplicate detection."""
    gray = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2GRAY)
    thumb = cv2.resize(gray, (size, size), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    thumb -= float(thumb.mean())
    norm = float(np.linalg.norm(thumb))
    if norm > 1e-6:
        thumb /= norm
    return thumb


def compute_fingerprint_similarity(fp_a: np.ndarray, fp_b: np.ndarray) -> float:
    """Cosine similarity in [-1, 1] between two image fingerprints."""
    norm_a = float(np.linalg.norm(fp_a))
    norm_b = float(np.linalg.norm(fp_b))
    if norm_a <= 1e-6 and norm_b <= 1e-6:
        return 1.0
    if norm_a <= 1e-6 or norm_b <= 1e-6:
        return 0.0
    return float(np.dot(fp_a, fp_b))


def resolve_cpu_workers(config: FaceMovieConfig) -> int:
    """
    Resolve the number of worker processes for the image checking stage.

    cpu_workers=None ('auto') uses every CPU core but one, so the main process stays
    responsive; with a single core available that degrades to one worker.
    """
    if config.performance.cpu_workers is not None:
        return max(1, config.performance.cpu_workers)
    return max(1, (os.cpu_count() or 1) - 1)


def _check_single_image(
    img_raw: ImageRaw,
    target_norm: str,
    target_eye_px: float,
    config: FaceMovieConfig,
    detector: LandmarkDetector | None,
) -> dict[str, Any]:
    """
    Run all per-image, order-independent work: decode, digiKam region matching,
    date extraction, landmark detection, and the QA thresholds.

    Returns a stage result consumed by check_and_process_images, which applies the
    order-dependent near-duplicate filter afterwards. The image bytes stay in the
    caller, so they are never sent back from a worker process.
    """
    q = config.quality
    matched = {"person_matched": False}

    def excluded(reason_code: str, reason_message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "status": "excluded",
            "person_matched": matched["person_matched"],
            "reason_code": reason_code,
            "reason_message": reason_message,
            "details": details or {},
        }

    # 1. Decode & EXIF orient
    try:
        rgb, raw_size, upright_size, orientation, pil_orig = decode_upright_rgb(img_raw.image)
    except Exception as exc:
        return excluded("decode_error", f"Could not decode image: {exc}")

    # 2. Read digiKam XMP / sidecar regions and match target person strictly
    all_regions = collect_face_regions(
        img_raw.path,
        img_raw.image,
        read_embedded_xmp=config.metadata.read_embedded_xmp,
        read_xmp_sidecars=config.metadata.read_xmp_sidecars,
    )
    matching_regions = [r for r in all_regions if normalize_person_name(r.person_name) == target_norm]
    matched["person_matched"] = bool(matching_regions)

    if not matching_regions:
        return excluded(
            "person_not_found",
            f"No digiKam face region for '{config.person.name}' found.",
            {"found_persons": [r.person_name for r in all_regions]},
        )
    if len(matching_regions) > 1:
        return excluded(
            "ambiguous_person_region",
            f"Found {len(matching_regions)} regions for '{config.person.name}'; skipping ambiguous image.",
        )

    region = matching_regions[0]
    pixel_box = map_region_to_upright_pixels(region, raw_size, upright_size, orientation)
    if pixel_box is None:
        return excluded("invalid_region", "Face region coordinates are invalid or outside the image bounds.")

    fx, fy, fw, fh = pixel_box

    # 3. Read creation date (EXIF primary, XMP fallback, never mtime)
    embedded_xmp = extract_embedded_xmp(img_raw.image) if config.metadata.read_embedded_xmp else None
    creation_date, date_source = extract_creation_date(pil_orig, embedded_xmp)
    if creation_date is None:
        return excluded("missing_timestamp_data", "Image lacks EXIF or XMP creation timestamp.")

    # 4. QA: Minimum source face size
    if min(fw, fh) < q.min_face_size_px:
        return excluded(
            "face_too_small",
            f"Face region {fw}x{fh} is below min_face_size_px={q.min_face_size_px}.",
            {"face_resolution": [fw, fh]},
        )

    # 5. Detect facial landmarks constrained to the digiKam face region
    lm_res = detector.detect_in_region(rgb, pixel_box) if detector is not None else None
    if lm_res is None:
        return excluded("landmarks_not_found", "Could not detect facial landmarks inside the digiKam face region.")

    # 6. QA: Upscale factor check
    upscale_factor = target_eye_px / max(lm_res.inter_ocular_px, 1e-6)
    if upscale_factor > q.max_upscale_factor:
        return excluded(
            "upscale_exceeded",
            (
                f"Required upscale factor {upscale_factor:.2f}x exceeds "
                f"max_upscale_factor={q.max_upscale_factor:.2f}x."
            ),
            {"upscale_factor": round(upscale_factor, 3), "inter_ocular_px": round(lm_res.inter_ocular_px, 1)},
        )

    # 7. QA: Optional visibility check (pose / landmark plausibility)
    if q.check_visibility:
        vis_ok, vis_msg = evaluate_visibility(lm_res, max_roll_deg=q.max_roll_deg, max_yaw_ratio=q.max_yaw_ratio)
        if not vis_ok:
            return excluded(
                "visibility_failed",
                vis_msg,
                {"roll_deg": round(lm_res.roll_deg, 1), "yaw_ratio": round(lm_res.yaw_ratio, 3)},
            )

    # 8. QA: Optional blurriness check
    blur_score = compute_face_blur_score(rgb, pixel_box)
    if q.check_blur and blur_score < q.blur_threshold:
        return excluded(
            "blur_failed",
            f"Face sharpness {blur_score:.1f} is below blur_threshold={q.blur_threshold:.1f}.",
            {"blur_score": round(blur_score, 2)},
        )

    return {
        "status": "candidate",
        "person_matched": True,
        "image_resolution": upright_size,
        "face_region": pixel_box,
        "face_resolution": (fw, fh),
        "person_name": region.person_name,
        "region_source": f"{region.source_kind}_{region.schema}",
        "creation_date": creation_date,
        "date_source": date_source,
        "exif_orientation": orientation,
        "landmarks": lm_res.as_dict(),
        "fingerprint": compute_image_fingerprint(rgb),
        "upscale_factor": upscale_factor,
        "blur_score": blur_score,
        "inter_ocular_px": lm_res.inter_ocular_px,
        "roll_deg": lm_res.roll_deg,
        "yaw_ratio": lm_res.yaw_ratio,
    }


def evaluate_visibility(lm: FaceLandmarksResult, max_roll_deg: float, max_yaw_ratio: float) -> tuple[bool, str]:
    """
    Check landmark plausibility, head roll/yaw, and basic occlusion/orientation.
    Returns (is_ok, failure_detail).
    """
    if lm.right_eye[0] <= lm.left_eye[0]:
        return False, "Eyes are inverted or swapped."
    eye_mid_y = (lm.left_eye[1] + lm.right_eye[1]) / 2.0
    if lm.nose_tip[1] <= eye_mid_y:
        return False, "Nose tip is not below eye line."
    if lm.mouth_center[1] <= lm.nose_tip[1]:
        return False, "Mouth center is not below nose tip."
    if lm.inter_ocular_px < 10.0:
        return False, f"Inter-ocular distance too small ({lm.inter_ocular_px:.1f} px)."
    if abs(lm.roll_deg) > max_roll_deg:
        return False, f"Head roll {lm.roll_deg:.1f} deg exceeds limit ({max_roll_deg:.1f} deg)."
    if lm.yaw_ratio > max_yaw_ratio:
        return False, f"Head yaw ratio {lm.yaw_ratio:.2f} exceeds limit ({max_yaw_ratio:.2f})."
    return True, ""


def _init_check_worker(model_path: str) -> None:
    """Pool initializer: give each worker process its own MediaPipe detector."""
    global _WORKER_DETECTOR
    cv2.setNumThreads(0)  # keep library-internal threading from oversubscribing the cores
    _WORKER_DETECTOR = LandmarkDetector(Path(model_path))


def _check_worker_task(payload: tuple[Path, str, float, FaceMovieConfig]) -> dict[str, Any]:
    """
    Run the per-image stage inside a worker process.

    Only the file path crosses the process boundary; the worker re-reads the bytes
    from disk, which is far cheaper than pickling several MB of image data per image.
    """
    img_path, target_norm, target_eye_px, config = payload
    try:
        img_raw = ImageRaw(path=img_path, image=img_path.read_bytes())
    except OSError as exc:
        return {"status": "excluded", "person_matched": False, "reason_code": "decode_error", "reason_message": f"Could not read image: {exc}", "details": {}}
    return _check_single_image(img_raw, target_norm, target_eye_px, config, _WORKER_DETECTOR)


def _run_stage_checks(
    images: List[ImageRaw],
    config: FaceMovieConfig,
    target_norm: str,
    target_eye_px: float,
    landmark_detector: LandmarkDetector | None,
    workers: int,
    show_progress: bool,
) -> List[dict[str, Any]]:
    """
    Run the order-independent per-image stage for every image, in parallel when possible.

    A caller-injected detector (used by the tests) cannot be pickled to worker processes,
    so that case stays in-process. Results are returned in input order.
    """
    workers = min(workers, max(1, len(images)))
    if landmark_detector is not None or workers <= 1:
        own_detector = landmark_detector is None
        detector = landmark_detector
        if own_detector:
            ensure_landmark_model(config.alignment.landmark_model_path)
            detector = LandmarkDetector(config.alignment.landmark_model_path)
        stages: List[dict[str, Any]] = []
        try:
            for img_raw in tqdm(images, desc="Checking images", unit="img", disable=not show_progress):
                stages.append(_check_single_image(img_raw, target_norm, target_eye_px, config, detector))
        finally:
            if own_detector:
                detector.close()
        return stages

    ensure_landmark_model(config.alignment.landmark_model_path)
    stages = [{} for _ in images]
    executor = ProcessPoolExecutor(
        max_workers=workers,
        initializer=_init_check_worker,
        initargs=(str(config.alignment.landmark_model_path),),
    )
    try:
        futures = {
            executor.submit(_check_worker_task, (img_raw.path, target_norm, target_eye_px, config)): idx
            for idx, img_raw in enumerate(images)
        }
        with tqdm(total=len(images), desc="Checking images", unit="img", disable=not show_progress) as bar:
            for future in as_completed(futures):
                idx = futures[future]
                stages[idx] = future.result()
                bar.update(1)
        return stages
    except BrokenProcessPool as exc:
        logger.warning("Parallel image checking failed (%s); falling back to a single process.", exc)
        return _run_stage_checks(images, config, target_norm, target_eye_px, None, 1, show_progress)
    finally:
        executor.shutdown(cancel_futures=True)


def check_and_process_images(
    images: List[ImageRaw],
    config: FaceMovieConfig,
    landmark_detector: LandmarkDetector | None = None,
    show_progress: bool = True,
) -> CheckResult:
    """
    Filter images by digiKam face tags, extract landmarks within the target person's region,
    and run quality checks (source resolution, upscale factor, visibility, optional blur).

    The per-image work is spread over 'performance.cpu_workers' worker processes (default:
    every CPU core but one). The order-dependent near-duplicate and yearly-limit filters
    stay in the main process, so the outcome matches a single-threaded run.
    """
    target_norm = normalize_person_name(config.person.name)
    target_eye_px = compute_reference_eye_distance(
        config.video.height,
        config.framing.mode,
        config.alignment.face_margin,
    )

    workers = resolve_cpu_workers(config)
    stages = _run_stage_checks(images, config, target_norm, target_eye_px, landmark_detector, workers, show_progress)

    accepted: List[ImageRefined] = []
    excluded: List[ExcludedImage] = []
    accepted_fingerprints: List[tuple[datetime, np.ndarray, Path]] = []
    person_matched = 0
    missing_date_count = 0

    for img_raw, stage in zip(images, stages):
        if stage["person_matched"]:
            person_matched += 1

        if stage["status"] == "excluded":
            if stage["reason_code"] == "missing_timestamp_data":
                missing_date_count += 1
            excluded.append(
                ExcludedImage(
                    path=img_raw.path,
                    reason_code=stage["reason_code"],
                    reason_message=stage["reason_message"],
                    details=stage["details"],
                )
            )
            continue

        creation_date: datetime = stage["creation_date"]

        # QA: Skip near-duplicate images within 24 hours of an already accepted capture timestamp
        if config.quality.skip_similar_images:
            fp = stage["fingerprint"]
            duplicate_match: tuple[Path, float, float] | None = None
            for acc_dt, acc_fp, acc_path in accepted_fingerprints:
                dt_diff_sec = abs((creation_date - acc_dt).total_seconds())
                if dt_diff_sec <= 86400.0:
                    sim = compute_fingerprint_similarity(fp, acc_fp)
                    if sim >= config.quality.similarity_threshold:
                        duplicate_match = (acc_path, sim, dt_diff_sec)
                        break

            if duplicate_match is not None:
                dup_path, sim, dt_diff_sec = duplicate_match
                excluded.append(
                    ExcludedImage(
                        path=img_raw.path,
                        reason_code="similar_image",
                        reason_message=(
                            f"Image is too similar ({sim:.3f}) to '{dup_path.name}' "
                            f"taken {dt_diff_sec / 3600.0:.1f}h apart."
                        ),
                        details={
                            "similar_to": str(dup_path),
                            "similarity": round(sim, 4),
                            "time_diff_hours": round(dt_diff_sec / 3600.0, 2),
                        },
                    )
                )
                continue

            accepted_fingerprints.append((creation_date, fp, img_raw.path))

        accepted.append(
            ImageRefined(
                path=img_raw.path,
                image=img_raw.image,
                image_resolution=stage["image_resolution"],
                face_region=stage["face_region"],
                face_resolution=stage["face_resolution"],
                person_name=stage["person_name"],
                region_source=stage["region_source"],
                creation_date=creation_date,
                date_source=stage["date_source"],
                exif_orientation=stage["exif_orientation"],
                landmarks=stage["landmarks"],
                qa_details={
                    "upscale_factor": round(stage["upscale_factor"], 3),
                    "inter_ocular_px": round(stage["inter_ocular_px"], 1),
                    "roll_deg": round(stage["roll_deg"], 1),
                    "yaw_ratio": round(stage["yaw_ratio"], 3),
                    "blur_score": round(stage["blur_score"], 2),
                },
            )
        )

    if config.quality.max_images_per_same_year is not None:
        accepted, year_excluded = apply_yearly_limit(
            accepted,
            limit=config.quality.max_images_per_same_year,
            rule=config.quality.max_images_per_same_year_rule,
        )
        excluded.extend(year_excluded)

    reason_counts = dict(Counter(e.reason_code for e in excluded))
    summary = CheckSummary(
        total_found=len(images),
        person_matched=person_matched,
        accepted=len(accepted),
        excluded_by_reason=reason_counts,
        missing_date_count=missing_date_count,
    )
    return CheckResult(accepted=accepted, excluded=excluded, summary=summary)


def apply_yearly_limit(
    accepted: List[ImageRefined],
    limit: int,
    rule: Literal["equal", "random"] = "equal",
) -> tuple[List[ImageRefined], List[ExcludedImage]]:
    """
    Limit the number of accepted images per capture year after all other QA filters.
    - 'equal': distributes the quota evenly across the 4 quarters (Q1-Q4), redistributing
      unused slots from sparser quarters to fuller quarters.
    - 'random': samples up to 'limit' images randomly from that year.
    """
    by_year: dict[int, List[ImageRefined]] = defaultdict(list)
    no_year: List[ImageRefined] = []
    for img in accepted:
        if img.creation_date is None:
            no_year.append(img)
        else:
            by_year[img.creation_date.year].append(img)

    kept: List[ImageRefined] = list(no_year)
    excluded: List[ExcludedImage] = []

    for year in sorted(by_year):
        year_imgs = by_year[year]
        if len(year_imgs) <= limit:
            kept.extend(year_imgs)
            continue

        if rule == "random":
            selected_set = set(random.sample(range(len(year_imgs)), limit))
            selected_imgs = [img for idx, img in enumerate(year_imgs) if idx in selected_set]
        else:
            # Sort chronologically within the year and bucket into Q1..Q4
            sorted_year = sorted(year_imgs, key=lambda i: (i.creation_date, str(i.path).lower()))
            quarters: list[list[ImageRefined]] = [[], [], [], []]
            for img in sorted_year:
                assert img.creation_date is not None
                q_idx = (img.creation_date.month - 1) // 3
                quarters[q_idx].append(img)

            # Round-robin allocation across quarters so sparse quarters are compensated by fuller ones
            quotas = [0, 0, 0, 0]
            remaining = limit
            while remaining > 0:
                progressed = False
                for q_idx in range(4):
                    if remaining == 0:
                        break
                    if quotas[q_idx] < len(quarters[q_idx]):
                        quotas[q_idx] += 1
                        remaining -= 1
                        progressed = True
                if not progressed:
                    break

            selected_imgs = []
            for q_idx in range(4):
                q_list = quarters[q_idx]
                q_quota = quotas[q_idx]
                if q_quota <= 0:
                    continue
                if q_quota >= len(q_list):
                    selected_imgs.extend(q_list)
                else:
                    # Pick evenly spaced indices across the quarter
                    indices = [int(round(i)) for i in np.linspace(0, len(q_list) - 1, q_quota)]
                    selected_imgs.extend(q_list[i] for i in indices)

        selected_paths = {img.path for img in selected_imgs}
        for img in year_imgs:
            if img.path in selected_paths:
                kept.append(img)
            else:
                excluded.append(
                    ExcludedImage(
                        path=img.path,
                        reason_code="max_images_per_same_year_reached",
                        reason_message=f"Year {year} exceeded max_images_per_same_year={limit} (rule={rule}).",
                        details={"year": year, "limit": limit, "rule": rule, "year_total": len(year_imgs)},
                    )
                )

    return kept, excluded
