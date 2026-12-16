"""Image validation, digiKam person filtering, landmark detection, and QA checks."""

from __future__ import annotations

import io
import logging
from collections import Counter
from dataclasses import dataclass
from typing import List

import cv2
import numpy as np
from PIL import Image, ImageOps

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
    person_matched = 0
    missing_date_count = 0

    own_detector = False
    if landmark_detector is None:
        landmark_detector = LandmarkDetector(config.alignment.landmark_model_path)
        own_detector = True

    try:
        for img_raw in images:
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

            # 3. QA: Minimum source face size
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

            # 8. Extract creation date (EXIF primary, XMP fallback, never mtime)
            embedded_xmp = extract_embedded_xmp(img_raw.image) if config.metadata.read_embedded_xmp else None
            creation_date, date_source = extract_creation_date(pil_orig, embedded_xmp)
            if creation_date is None:
                missing_date_count += 1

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

    reason_counts = dict(Counter(e.reason_code for e in excluded))
    summary = CheckSummary(
        total_found=len(images),
        person_matched=person_matched,
        accepted=len(accepted),
        excluded_by_reason=reason_counts,
        missing_date_count=missing_date_count,
    )
    return CheckResult(accepted=accepted, excluded=excluded, summary=summary)
