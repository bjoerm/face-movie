"""Image validation, digiKam person filtering, landmark detection, and QA checks."""

from __future__ import annotations

import io
import logging
import math
import os
import random
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, List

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
    map_db_pixels_to_upright_pixels,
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
    # Sampling bookkeeping: how many photos were actually opened, and how many were
    # never checked because their quarter already reached max_images_per_same_quarter.
    checked: int = 0
    skipped_by_sampling: int = 0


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

    The two full-resolution copies (orientation transpose and RGB conversion) are skipped
    when they would be no-ops, which is the common case and costs ~30 % of the decode time.
    """
    pil_image = Image.open(io.BytesIO(image_bytes))
    pil_image.load()
    raw_size = pil_image.size
    exif = pil_image.getexif()
    orientation = int(exif.get(274, 1)) if exif else 1
    upright_pil = pil_image
    # PIL treats an unknown orientation as 1; 0 appears in some writers' output.
    if orientation not in (0, 1):
        upright_pil = ImageOps.exif_transpose(pil_image)
    if upright_pil.mode != "RGB":
        upright_pil = upright_pil.convert("RGB")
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


# Geometry-tolerant near-duplicate detection (stage 2 after the 32x32 cosine fingerprint).
_ORB_LONG_SIDE = 320
_ORB_MAX_FEATURES = 500
_ORB_LOWE_RATIO = 0.75
_ORB_RANSAC_PX = 5.0
_ORB_MIN_SCALE = 0.4
_ORB_MAX_SCALE = 2.5
SIMILARITY_MIN_INLIERS = 15


def compute_fingerprint_similarity(fp_a: np.ndarray, fp_b: np.ndarray) -> float:
    """Cosine similarity in [-1, 1] between two image fingerprints."""
    norm_a = float(np.linalg.norm(fp_a))
    norm_b = float(np.linalg.norm(fp_b))
    if norm_a <= 1e-6 and norm_b <= 1e-6:
        return 1.0
    if norm_a <= 1e-6 or norm_b <= 1e-6:
        return 0.0
    return float(np.dot(fp_a, fp_b))


def compute_orb_features(
    rgb_image: np.ndarray,
    long_side: int = _ORB_LONG_SIDE,
    nfeatures: int = _ORB_MAX_FEATURES,
) -> tuple[np.ndarray, np.ndarray | None]:
    """
    Extract picklable ORB keypoints (N, 2) float32 and descriptors (N, 32) uint8.

    The image is downscaled with aspect ratio preserved so cropped/re-scanned copies keep
    their local features at the same scale, and CLAHE stabilizes low-contrast scans.
    """
    gray = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    if h < 2 or w < 2:
        return np.empty((0, 2), dtype=np.float32), None
    scale = long_side / max(h, w)
    if scale < 1.0:
        small = cv2.resize(
            gray,
            (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        small = gray
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(small)
    orb = cv2.ORB_create(nfeatures=nfeatures)
    keypoints, descriptors = orb.detectAndCompute(enhanced, None)
    if not keypoints or descriptors is None:
        return np.empty((0, 2), dtype=np.float32), None
    pts = np.asarray([kp.pt for kp in keypoints], dtype=np.float32)
    return pts, descriptors


def compute_geometric_inliers(
    kp_a: np.ndarray,
    des_a: np.ndarray | None,
    kp_b: np.ndarray,
    des_b: np.ndarray | None,
    *,
    ratio_thresh: float = _ORB_LOWE_RATIO,
    ransac_px: float = _ORB_RANSAC_PX,
) -> int:
    """
    Count geometrically consistent ORB matches between two images via RANSAC similarity fit.

    Returns 0 when either image has too few descriptors, matches fail Lowe's ratio test,
    or the estimated affine scale is degenerate.
    """
    if des_a is None or des_b is None or len(des_a) < 2 or len(des_b) < 2:
        return 0
    if len(kp_a) == 0 or len(kp_b) == 0:
        return 0
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    raw_matches = matcher.knnMatch(des_a, des_b, k=2)
    good = [m for pair in raw_matches if len(pair) == 2 for m, n in [pair] if m.distance < ratio_thresh * n.distance]
    if len(good) < 4:
        return 0
    src = kp_a[[m.queryIdx for m in good]].reshape(-1, 1, 2)
    dst = kp_b[[m.trainIdx for m in good]].reshape(-1, 1, 2)
    matrix, mask = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=ransac_px)
    if matrix is None or mask is None:
        return 0
    scale = math.hypot(float(matrix[0, 0]), float(matrix[1, 0]))
    if not (_ORB_MIN_SCALE <= scale <= _ORB_MAX_SCALE):
        return 0
    return int(mask.sum())


def are_images_similar(
    fp_a: np.ndarray,
    orb_a: tuple[np.ndarray, np.ndarray | None],
    fp_b: np.ndarray,
    orb_b: tuple[np.ndarray, np.ndarray | None],
    *,
    similarity_threshold: float,
    min_inliers: int = SIMILARITY_MIN_INLIERS,
) -> tuple[bool, float, int, str]:
    """
    Decide whether two images are near-duplicates using a fast two-stage check:
    1. Normalized 32x32 grayscale cosine similarity (catches exact/color/flat matches fast).
    2. ORB + RANSAC similarity inliers (catches crops, tilts, scan shifts, and burst shots).

    Returns (is_similar, cosine_similarity, orb_inliers, match_method).
    """
    cos_sim = compute_fingerprint_similarity(fp_a, fp_b)
    if cos_sim >= similarity_threshold:
        return True, cos_sim, 0, "fingerprint"
    inliers = compute_geometric_inliers(orb_a[0], orb_a[1], orb_b[0], orb_b[1])
    if inliers >= min_inliers:
        return True, cos_sim, inliers, "orb_inliers"
    return False, cos_sim, inliers, ""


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
    order-dependent near-duplicate and per-quarter-limit filters afterwards. The bytes are read
    here and dropped again, so they never cross the process boundary; the source stage stays
    path-only and the finally kept images are the only ones read once more.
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

    # 0. Read the file once (bytes may already be cached on the record)
    try:
        image_bytes = img_raw.load_bytes()
    except OSError as exc:
        return excluded("decode_error", f"Could not read image: {exc}")

    # 1. Decode & EXIF orient
    try:
        rgb, raw_size, upright_size, orientation, pil_orig = decode_upright_rgb(image_bytes)
    except Exception as exc:
        return excluded("decode_error", f"Could not decode image: {exc}")

    # 2. Read digiKam XMP / sidecar regions and match target person strictly
    all_regions = collect_face_regions(
        img_raw.path,
        image_bytes,
        read_embedded_xmp=config.metadata.read_embedded_xmp,
        read_xmp_sidecars=config.metadata.read_xmp_sidecars,
    )
    matching_regions = [r for r in all_regions if normalize_person_name(r.person_name) == target_norm]
    matched["person_matched"] = bool(matching_regions) or img_raw.db_face_region is not None or img_raw.db_ambiguous_region

    # XMP regions win; the database region is only a fallback for files without XMP tags.
    if len(matching_regions) > 1:
        return excluded(
            "ambiguous_person_region",
            f"Found {len(matching_regions)} regions for '{config.person.name}'; skipping ambiguous image.",
        )
    if matching_regions:
        region = matching_regions[0]
        pixel_box = map_region_to_upright_pixels(region, raw_size, upright_size, orientation)
        region_source = f"{region.source_kind}_{region.schema}"
        person_name = region.person_name
    elif img_raw.db_ambiguous_region:
        return excluded(
            "ambiguous_person_region",
            f"Found several database regions for '{config.person.name}'; skipping ambiguous image.",
        )
    elif img_raw.db_face_region is not None:
        pixel_box = map_db_pixels_to_upright_pixels(img_raw.db_face_region, raw_size, upright_size, orientation)
        region_source = "digikam_db"
        person_name = config.person.name
    else:
        return excluded(
            "person_not_found",
            f"No digiKam face region for '{config.person.name}' found.",
            {"found_persons": [r.person_name for r in all_regions]},
        )

    if pixel_box is None:
        return excluded("invalid_region", "Face region coordinates are invalid or outside the image bounds.")

    fx, fy, fw, fh = pixel_box

    # 3. Read creation date (EXIF primary, XMP fallback, database as last resort, never mtime)
    embedded_xmp = extract_embedded_xmp(image_bytes) if config.metadata.read_embedded_xmp else None
    creation_date, date_source = extract_creation_date(pil_orig, embedded_xmp)
    if creation_date is None and img_raw.db_creation_date is not None:
        creation_date, date_source = img_raw.db_creation_date, "digikam_db"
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

    # 8. QA: Optional blurriness check (only measured when it is actually used)
    should_check_blur = q.check_blur and (
        q.blur_check_after is None or creation_date.date() >= q.blur_check_after
    )
    blur_score = compute_face_blur_score(rgb, pixel_box) if should_check_blur else None
    if blur_score is not None and blur_score < q.blur_threshold:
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
        "person_name": person_name,
        "region_source": region_source,
        "creation_date": creation_date,
        "date_source": date_source,
        "exif_orientation": orientation,
        "landmarks": lm_res.as_dict(),
        "face_oval": list(lm_res.face_oval) if lm_res.face_oval else None,
        # Only needed by the order-dependent near-duplicate filter in the parent process.
        "fingerprint": compute_image_fingerprint(rgb) if q.skip_similar_images else None,
        "orb_features": compute_orb_features(rgb) if q.skip_similar_images else None,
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


def _check_worker_task(payload: tuple[Path, str, float, FaceMovieConfig, tuple, bool, str | None]) -> dict[str, Any]:
    """
    Run the per-image stage inside a worker process.

    Only the file path and the small digiKam database fields cross the process boundary;
    _check_single_image reads the bytes itself, so the source stage never has to.
    """
    img_path, target_norm, target_eye_px, config, db_region, db_ambiguous, db_date_str = payload
    img_raw = ImageRaw(
        path=img_path,
        db_face_region=db_region or None,
        db_ambiguous_region=db_ambiguous,
        db_creation_date=datetime.fromisoformat(db_date_str) if db_date_str else None,
    )
    return _check_single_image(img_raw, target_norm, target_eye_px, config, _WORKER_DETECTOR)


def _run_stage_checks(
    images: List[ImageRaw],
    config: FaceMovieConfig,
    target_norm: str,
    target_eye_px: float,
    landmark_detector: LandmarkDetector | None,
    workers: int,
    show_progress: bool,
    progress_desc: str = "Checking images",
    executor: ProcessPoolExecutor | None = None,
) -> List[dict[str, Any]]:
    """
    Run the order-independent per-image stage for every image, in parallel when possible.

    A caller-injected detector (used by the tests) cannot be pickled to worker processes,
    so that case stays in-process. When 'executor' is provided it is reused across rounds
    and its lifecycle stays with the caller. Results are returned in input order.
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
            for img_raw in tqdm(images, desc=progress_desc, unit="img", disable=not show_progress):
                stages.append(_check_single_image(img_raw, target_norm, target_eye_px, config, detector))
        finally:
            if own_detector:
                detector.close()
        return stages

    owns_executor = executor is None
    if owns_executor:
        ensure_landmark_model(config.alignment.landmark_model_path)
        executor = ProcessPoolExecutor(
            max_workers=workers,
            initializer=_init_check_worker,
            initargs=(str(config.alignment.landmark_model_path),),
        )
    stages = [{} for _ in images]
    try:
        futures = {
            executor.submit(
                _check_worker_task,
                (
                    img_raw.path,
                    target_norm,
                    target_eye_px,
                    config,
                    img_raw.db_face_region,
                    img_raw.db_ambiguous_region,
                    img_raw.db_creation_date.isoformat() if img_raw.db_creation_date else None,
                ),
            ): idx
            for idx, img_raw in enumerate(images)
        }
        with tqdm(total=len(images), desc=progress_desc, unit="img", disable=not show_progress) as bar:
            for future in as_completed(futures):
                idx = futures[future]
                stages[idx] = future.result()
                bar.update(1)
        return stages
    except BrokenProcessPool as exc:
        if not owns_executor:
            raise
        logger.warning("Parallel image checking failed (%s); falling back to a single process.", exc)
        return _run_stage_checks(images, config, target_norm, target_eye_px, None, 1, show_progress, progress_desc)
    finally:
        if owns_executor:
            executor.shutdown(cancel_futures=True)


def _quarter_key(dt: datetime | None) -> tuple[int, int] | None:
    """Calendar quarter of a capture date as (year, quarter) with quarter in 1..4."""
    if dt is None:
        return None
    return (dt.year, (dt.month - 1) // 3 + 1)


class _QuarterSampler:
    """
    Decide which photos are worth opening at all when a per-quarter cap is active.

    The photos are pooled per (year, quarter) of the digiKam creation date, so the quota
    can be settled before a single file is read. Every round takes from each quarter that
    is still below the cap, never more than it still needs and never more than its pool
    holds left. High digiKam star ratings (4/5) are offered first when
    'pick_high_rated_images' is on; the pools are shuffled using 'quality.sampling_seed'
    (fresh randomness by default when None, or reproducible when set to an integer).
    """

    def __init__(self, images: List[ImageRaw], config: FaceMovieConfig) -> None:
        limit = config.quality.max_images_per_same_quarter
        assert limit is not None
        self.limit = limit
        self.pools: dict[tuple[int, int], List[ImageRaw]] = defaultdict(list)
        for img in images:
            key = _quarter_key(img.db_creation_date)
            if key is not None:
                self.pools[key].append(img)

        rng = random.Random(config.quality.sampling_seed)
        for key in sorted(self.pools):
            pool = self.pools[key]
            if config.quality.pick_high_rated_images:
                # digiKam stores -1 and 0 for "unrated"; 1-3 count as ordinary photos here.
                high = [i for i in pool if (i.db_rating or 0) >= 4]
                rest = [i for i in pool if (i.db_rating or 0) < 4]
                rng.shuffle(high)
                rng.shuffle(rest)
                pool[:] = high + rest
            else:
                rng.shuffle(pool)
        self.taken: dict[tuple[int, int], int] = {key: 0 for key in self.pools}
        self.kept: dict[tuple[int, int], int] = {key: 0 for key in self.pools}

    def next_batch(self, min_batch: int = 0) -> List[ImageRaw]:
        """
        Photos still missing from the quarters that are open, or empty when all are settled.

        When 'min_batch' exceeds the exact missing count (used for refill rounds), extra
        candidates are distributed round-robin across open quarters with remaining pool
        items so worker processes stay busy instead of running many tiny rounds.
        Each quarter's candidates are emitted contiguously in pool order so high-rated
        photos stay ahead of lower-rated ones.
        """
        open_keys: List[tuple[int, int]] = []
        take_by_key: dict[tuple[int, int], int] = {}
        avail_by_key: dict[tuple[int, int], int] = {}
        total_take = 0
        for key in sorted(self.pools):
            missing = self.limit - self.kept[key]
            available = len(self.pools[key]) - self.taken[key]
            if missing <= 0 or available <= 0:
                continue
            take = min(missing, available)
            open_keys.append(key)
            take_by_key[key] = take
            avail_by_key[key] = available
            total_take += take

        while total_take < min_batch:
            progressed = False
            for key in open_keys:
                if take_by_key[key] < avail_by_key[key]:
                    take_by_key[key] += 1
                    total_take += 1
                    progressed = True
                    if total_take >= min_batch:
                        break
            if not progressed:
                break

        batch: List[ImageRaw] = []
        for key in open_keys:
            pool = self.pools[key]
            take = take_by_key[key]
            start = self.taken[key]
            batch.extend(pool[start : start + take])
            self.taken[key] = start + take
        return batch

    def is_full(self, img_raw: ImageRaw) -> bool:
        """Return True when the photo's quarter has already reached the cap."""
        key = _quarter_key(img_raw.db_creation_date)
        return key is not None and self.kept[key] >= self.limit

    def register(self, img_raw: ImageRaw) -> None:
        """Count one photo as kept in the quarter it was sampled from."""
        key = _quarter_key(img_raw.db_creation_date)
        if key is not None:
            self.kept[key] += 1


def _sampling_active(images: List[ImageRaw], config: FaceMovieConfig) -> bool:
    """
    Quarter sampling only pays off in 'digikam_db' mode, where the capture quarter and the
    star rating are known from the database before a photo is opened.
    """
    if config.paths.input_source != "digikam_db" or config.quality.max_images_per_same_quarter is None:
        return False
    return any(i.db_creation_date is not None for i in images)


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
    every CPU core but one). The order-dependent near-duplicate and per-quarter-limit filters
    stay in the main process, so the outcome matches a single-threaded run.

    In 'digikam_db' mode with a per-quarter cap, the photos to check are sampled per
    (year, quarter) from the database first, so the photos that the cap would discard anyway
    are never read: rounds of sampling run until every quarter is full or exhausted, and
    the near-duplicate filter of one round is what opens the next round for a quarter.
    """
    target_norm = normalize_person_name(config.person.name)
    target_eye_px = compute_reference_eye_distance(
        config.video.height,
        config.framing.mode,
        config.alignment.focus_on_face,
    )

    workers = resolve_cpu_workers(config)
    sampler = _QuarterSampler(images, config) if _sampling_active(images, config) else None

    accepted: List[ImageRefined] = []
    excluded: List[ExcludedImage] = []
    accepted_fingerprints: List[tuple[datetime, np.ndarray, tuple[np.ndarray, np.ndarray | None], Path]] = []
    person_matched = 0
    missing_date_count = 0
    checked = 0

    round_idx = 0
    executor: ProcessPoolExecutor | None = None
    try:
        while True:
            if sampler is None:
                batch = images if round_idx == 0 else []
            elif round_idx == 0:
                # Photos without a database date cannot be put into a quarter, so they are always checked.
                batch = [i for i in images if i.db_creation_date is None] + sampler.next_batch()
            else:
                # Over-fetch in refill rounds so all worker processes stay busy instead of
                # running dozens of tiny rounds for one or two missing images.
                batch = sampler.next_batch(min_batch=workers if workers > 1 else 0)
            if not batch:
                break

            round_desc = "Checking images" if round_idx == 0 else f"Checking images (refill {round_idx})"
            if landmark_detector is None and workers > 1 and executor is None and len(batch) > 1:
                ensure_landmark_model(config.alignment.landmark_model_path)
                pool_size = workers if sampler is not None else min(workers, len(batch))
                executor = ProcessPoolExecutor(
                    max_workers=pool_size,
                    initializer=_init_check_worker,
                    initargs=(str(config.alignment.landmark_model_path),),
                )

            try:
                stages = _run_stage_checks(
                    batch,
                    config,
                    target_norm,
                    target_eye_px,
                    landmark_detector,
                    workers,
                    show_progress,
                    round_desc,
                    executor=executor,
                )
            except BrokenProcessPool as exc:
                logger.warning("Parallel image checking failed (%s); falling back to a single process.", exc)
                if executor is not None:
                    executor.shutdown(cancel_futures=True)
                    executor = None
                workers = 1
                stages = _run_stage_checks(
                    batch,
                    config,
                    target_norm,
                    target_eye_px,
                    None,
                    1,
                    show_progress,
                    round_desc,
                )
            checked += len(batch)
            round_idx += 1

            for img_raw, stage in zip(batch, stages):
                # Over-fetched refill candidates are processed in pool order; once a quarter
                # hits its cap, skip the remaining surplus results so high-rated priority holds.
                if sampler is not None and sampler.is_full(img_raw):
                    continue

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
                    empty_orb: tuple[np.ndarray, np.ndarray | None] = (np.empty((0, 2), dtype=np.float32), None)
                    orb_features = stage.get("orb_features") or empty_orb
                    duplicate_match: tuple[Path, float, int, str, float] | None = None
                    for acc_dt, acc_fp, acc_orb, acc_path in accepted_fingerprints:
                        dt_diff_sec = abs((creation_date - acc_dt).total_seconds())
                        if dt_diff_sec <= 86400.0:
                            is_dup, sim, inliers, match_method = are_images_similar(
                                fp,
                                orb_features,
                                acc_fp,
                                acc_orb,
                                similarity_threshold=config.quality.similarity_threshold,
                            )
                            if is_dup:
                                duplicate_match = (acc_path, sim, inliers, match_method, dt_diff_sec)
                                break

                    if duplicate_match is not None:
                        dup_path, sim, inliers, match_method, dt_diff_sec = duplicate_match
                        if match_method == "orb_inliers":
                            reason_msg = (
                                f"Image is too similar ({inliers} geometric inliers, cos={sim:.3f}) "
                                f"to '{dup_path.name}' taken {dt_diff_sec / 3600.0:.1f}h apart."
                            )
                        else:
                            reason_msg = (
                                f"Image is too similar ({sim:.3f}) to '{dup_path.name}' "
                                f"taken {dt_diff_sec / 3600.0:.1f}h apart."
                            )
                        excluded.append(
                            ExcludedImage(
                                path=img_raw.path,
                                reason_code="similar_image",
                                reason_message=reason_msg,
                                details={
                                    "similar_to": str(dup_path),
                                    "similarity": round(sim, 4),
                                    "orb_inliers": inliers,
                                    "match_method": match_method,
                                    "time_diff_hours": round(dt_diff_sec / 3600.0, 2),
                                },
                            )
                        )
                        continue

                    accepted_fingerprints.append((creation_date, fp, orb_features, img_raw.path))

                # Candidates stay byte-free: the near-duplicate filter and the per-quarter limit only
                # need the path and the metadata, so the files those filters throw away are never
                # read a second time.
                accepted.append(
                    ImageRefined(
                        path=img_raw.path,
                        image_resolution=stage["image_resolution"],
                        face_region=stage["face_region"],
                        face_resolution=stage["face_resolution"],
                        person_name=stage["person_name"],
                        region_source=stage["region_source"],
                        creation_date=creation_date,
                        date_source=stage["date_source"],
                        exif_orientation=stage["exif_orientation"],
                        landmarks=stage["landmarks"],
                        face_oval=stage.get("face_oval"),
                        qa_details={
                            "upscale_factor": round(stage["upscale_factor"], 3),
                            "inter_ocular_px": round(stage["inter_ocular_px"], 1),
                            "roll_deg": round(stage["roll_deg"], 1),
                            "yaw_ratio": round(stage["yaw_ratio"], 3),
                            "blur_score": round(stage["blur_score"], 2) if stage["blur_score"] is not None else None,
                        },
                    )
                )
                if sampler is not None:
                    sampler.register(img_raw)
    finally:
        if executor is not None:
            executor.shutdown(cancel_futures=True)

    if config.quality.max_images_per_same_quarter is not None:
        accepted, quarter_excluded = apply_quarter_limit(
            accepted,
            limit=config.quality.max_images_per_same_quarter,
        )
        excluded.extend(quarter_excluded)

    # Only the finally kept images need their bytes for alignment and rendering.
    kept: List[ImageRefined] = []
    for img in accepted:
        try:
            img.image = img.load_bytes()
        except OSError as exc:
            excluded.append(
                ExcludedImage(
                    path=img.path,
                    reason_code="decode_error",
                    reason_message=f"Could not read image: {exc}",
                    details={},
                )
            )
            continue
        kept.append(img)
    accepted = kept

    reason_counts = dict(Counter(e.reason_code for e in excluded))
    summary = CheckSummary(
        total_found=len(images),
        person_matched=person_matched,
        accepted=len(accepted),
        excluded_by_reason=reason_counts,
        missing_date_count=missing_date_count,
        checked=checked,
        skipped_by_sampling=len(images) - checked,
    )
    return CheckResult(accepted=accepted, excluded=excluded, summary=summary)


def apply_quarter_limit(
    accepted: List[ImageRefined],
    limit: int,
) -> tuple[List[ImageRefined], List[ExcludedImage]]:
    """
    Limit the number of accepted images per capture quarter (calendar quarter of the year).
    Samples up to 'limit' photos randomly from each quarter that exceeds the limit.
    """
    by_quarter: dict[tuple[int, int], List[ImageRefined]] = defaultdict(list)
    no_date: List[ImageRefined] = []
    for img in accepted:
        key = _quarter_key(img.creation_date)
        if key is None:
            no_date.append(img)
        else:
            by_quarter[key].append(img)

    kept: List[ImageRefined] = list(no_date)
    excluded: List[ExcludedImage] = []

    for (year, quarter) in sorted(by_quarter):
        quarter_imgs = by_quarter[(year, quarter)]
        if len(quarter_imgs) <= limit:
            kept.extend(quarter_imgs)
            continue

        selected_set = set(random.sample(range(len(quarter_imgs)), limit))
        selected_paths = {img.path for idx, img in enumerate(quarter_imgs) if idx in selected_set}
        for img in quarter_imgs:
            if img.path in selected_paths:
                kept.append(img)
            else:
                excluded.append(
                    ExcludedImage(
                        path=img.path,
                        reason_code="max_images_per_same_quarter_reached",
                        reason_message=f"Quarter Q{quarter} of {year} exceeded max_images_per_same_quarter={limit}.",
                        details={"year": year, "quarter": quarter, "limit": limit, "quarter_total": len(quarter_imgs)},
                    )
                )

    return kept, excluded

