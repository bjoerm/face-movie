"""Image validation, digiKam person filtering, landmark detection, and QA checks."""

from __future__ import annotations

import io
import logging
import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Literal

import cv2
import numpy as np
from PIL import Image, ImageOps
from tqdm import tqdm

from face_movie.check_images.landmarks import FaceLandmarksResult, LandmarkDetector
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


def check_and_process_images(
    images: List[ImageRaw],
    config: FaceMovieConfig,
    landmark_detector: LandmarkDetector | None = None,
    show_progress: bool = True,
) -> CheckResult:
    """
    Filter images by digiKam face tags, extract landmarks within the target person's region,
    and run quality checks (source resolution, upscale factor, visibility, optional blur).
    """
    target_norm = normalize_person_name(config.person.name)
    target_eye_px = compute_reference_eye_distance(
        config.video.height,
        config.framing.mode,
        config.alignment.face_margin,
    )

    accepted: List[ImageRefined] = []
    excluded: List[ExcludedImage] = []
    accepted_fingerprints: List[tuple[datetime, np.ndarray, Path]] = []
    person_matched = 0
    missing_date_count = 0

    own_detector = False
    if landmark_detector is None:
        landmark_detector = LandmarkDetector(config.alignment.landmark_model_path)
        own_detector = True

    try:
        for img_raw in tqdm(images, desc="Checking images", unit="img", disable=not show_progress):
            # 1. Decode & EXIF orient
            try:
                rgb, raw_size, upright_size, orientation, pil_orig = decode_upright_rgb(img_raw.image)
            except Exception as exc:
                excluded.append(
                    ExcludedImage(
                        path=img_raw.path,
                        reason_code="decode_error",
                        reason_message=f"Could not decode image: {exc}",
                    )
                )
                continue

            # 2. Read digiKam XMP / sidecar regions and match target person strictly
            all_regions = collect_face_regions(
                img_raw.path,
                img_raw.image,
                read_embedded_xmp=config.metadata.read_embedded_xmp,
                read_xmp_sidecars=config.metadata.read_xmp_sidecars,
            )
            matching_regions = [r for r in all_regions if normalize_person_name(r.person_name) == target_norm]

            if not matching_regions:
                excluded.append(
                    ExcludedImage(
                        path=img_raw.path,
                        reason_code="person_not_found",
                        reason_message=f"No digiKam face region for '{config.person.name}' found.",
                        details={"found_persons": [r.person_name for r in all_regions]},
                    )
                )
                continue

            if len(matching_regions) > 1:
                excluded.append(
                    ExcludedImage(
                        path=img_raw.path,
                        reason_code="ambiguous_person_region",
                        reason_message=f"Found {len(matching_regions)} regions for '{config.person.name}'; skipping ambiguous image.",
                    )
                )
                continue

            person_matched += 1
            region = matching_regions[0]
            pixel_box = map_region_to_upright_pixels(region, raw_size, upright_size, orientation)
            if pixel_box is None:
                excluded.append(
                    ExcludedImage(
                        path=img_raw.path,
                        reason_code="invalid_region",
                        reason_message="Face region coordinates are invalid or outside the image bounds.",
                    )
                )
                continue

            fx, fy, fw, fh = pixel_box

            # 3. Extract creation date (EXIF primary, XMP fallback, never mtime)
            embedded_xmp = extract_embedded_xmp(img_raw.image) if config.metadata.read_embedded_xmp else None
            creation_date, date_source = extract_creation_date(pil_orig, embedded_xmp)
            if creation_date is None:
                missing_date_count += 1
                excluded.append(
                    ExcludedImage(
                        path=img_raw.path,
                        reason_code="missing_timestamp_data",
                        reason_message="Image lacks EXIF or XMP creation timestamp.",
                    )
                )
                continue

            # 4. QA: Minimum source face size
            if min(fw, fh) < config.quality.min_face_size_px:
                excluded.append(
                    ExcludedImage(
                        path=img_raw.path,
                        reason_code="face_too_small",
                        reason_message=f"Face region {fw}x{fh} is below min_face_size_px={config.quality.min_face_size_px}.",
                        details={"face_resolution": [fw, fh]},
                    )
                )
                continue

            # 4. Detect facial landmarks constrained to the digiKam face region
            lm_res = landmark_detector.detect_in_region(rgb, pixel_box)
            if lm_res is None:
                excluded.append(
                    ExcludedImage(
                        path=img_raw.path,
                        reason_code="landmarks_not_found",
                        reason_message="Could not detect facial landmarks inside the digiKam face region.",
                    )
                )
                continue

            # 5. QA: Upscale factor check
            upscale_factor = target_eye_px / max(lm_res.inter_ocular_px, 1e-6)
            if upscale_factor > config.quality.max_upscale_factor:
                excluded.append(
                    ExcludedImage(
                        path=img_raw.path,
                        reason_code="upscale_exceeded",
                        reason_message=(
                            f"Required upscale factor {upscale_factor:.2f}x exceeds "
                            f"max_upscale_factor={config.quality.max_upscale_factor:.2f}x."
                        ),
                        details={"upscale_factor": round(upscale_factor, 3), "inter_ocular_px": round(lm_res.inter_ocular_px, 1)},
                    )
                )
                continue

            # 6. QA: Optional visibility check (pose / landmark plausibility)
            if config.quality.check_visibility:
                vis_ok, vis_msg = evaluate_visibility(
                    lm_res,
                    max_roll_deg=config.quality.max_roll_deg,
                    max_yaw_ratio=config.quality.max_yaw_ratio,
                )
                if not vis_ok:
                    excluded.append(
                        ExcludedImage(
                            path=img_raw.path,
                            reason_code="visibility_failed",
                            reason_message=vis_msg,
                            details={"roll_deg": round(lm_res.roll_deg, 1), "yaw_ratio": round(lm_res.yaw_ratio, 3)},
                        )
                    )
                    continue

            # 7. QA: Optional blurriness check
            blur_score = compute_face_blur_score(rgb, pixel_box)
            if config.quality.check_blur and blur_score < config.quality.blur_threshold:
                excluded.append(
                    ExcludedImage(
                        path=img_raw.path,
                        reason_code="blur_failed",
                        reason_message=f"Face sharpness {blur_score:.1f} is below blur_threshold={config.quality.blur_threshold:.1f}.",
                        details={"blur_score": round(blur_score, 2)},
                    )
                )
                continue

            # 8. QA: Skip near-duplicate images within 24 hours of capture timestamp
            if config.quality.skip_similar_images:
                fp = compute_image_fingerprint(rgb)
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
                    image_resolution=upright_size,
                    face_region=pixel_box,
                    face_resolution=(fw, fh),
                    person_name=region.person_name,
                    region_source=f"{region.source_kind}_{region.schema}",
                    creation_date=creation_date,
                    date_source=date_source,
                    exif_orientation=orientation,
                    landmarks=lm_res.as_dict(),
                    qa_details={
                        "upscale_factor": round(upscale_factor, 3),
                        "inter_ocular_px": round(lm_res.inter_ocular_px, 1),
                        "roll_deg": round(lm_res.roll_deg, 1),
                        "yaw_ratio": round(lm_res.yaw_ratio, 3),
                        "blur_score": round(blur_score, 2),
                    },
                )
            )
    finally:
        if own_detector:
            landmark_detector.close()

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
