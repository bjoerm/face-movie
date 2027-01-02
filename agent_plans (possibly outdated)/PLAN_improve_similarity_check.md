# Plan: Improve Near-Duplicate Image Similarity Check

## Problem
The existing near-duplicate detector in `src/face_movie/check_images/check_images.py` only compares a 32×32 zero-mean L2-normalized grayscale thumbnail via cosine similarity (threshold `0.95`, 24-hour window).

Evaluation on the real near-duplicate test pairs in `temp_similar_images` (groups A–J, 12 positive pairs, all with `dt_diff = 0.0h`) showed that 5 of 12 pairs slipped past the check:
- **A1 vs A2** (`0.7207`): slight shift, ~5% zoom, ~1.6° tilt, scan contrast difference
- **F1 vs F2** (`0.8358`) and **F2 vs F3** (`0.8254`): ~8–9% vertical crop
- **G1 vs G2** (`0.4459`): ~22% vertical crop
- **J1 vs J2** (`0.8276`): burst shot taken 2 s apart with slight subject movement

## Solution Approach
Keep the fast 32×32 cosine fingerprint as stage 1 (catches exact copies, pure color/brightness/gamma changes, and flat/constant images in microseconds), and add a geometry-tolerant local feature check as stage 2:

1. **Feature extraction (`compute_orb_features`):**
   - Resize the grayscale image preserving aspect ratio so the longer side is `320` px (`cv2.INTER_AREA`).
   - Apply `CLAHE(clipLimit=2.0, tileGridSize=(8, 8))` so low-contrast scans yield consistent keypoints.
   - Run `cv2.ORB_create(nfeatures=500)` and convert keypoints to a picklable `(N, 2)` `float32` NumPy array alongside the `(N, 32)` `uint8` descriptors so results cross `ProcessPoolExecutor` boundaries safely on Windows.
2. **Geometric matching (`compute_geometric_inliers`):**
   - Match descriptors with `cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(..., k=2)` and Lowe's ratio test (`0.75`).
   - Estimate a 4-DOF similarity transform via `cv2.estimateAffinePartial2D(..., method=cv2.RANSAC, ransacReprojThreshold=5.0)`.
   - Reject degenerate scales outside `[0.4, 2.5]`.
   - Treat images as near-duplicates when `inliers >= 15`.
3. **Pipeline integration:**
   - Compute ORB features inside `_check_single_image()` only when `skip_similar_images` is enabled.
   - Inside `check_and_process_images()`, within the existing 24-hour window, run the fast cosine check first and fall back to ORB+RANSAC inliers if cosine similarity is below `similarity_threshold`.
   - Record `orb_inliers` and `match_method` (`"fingerprint"` or `"orb_inliers"`) in `ExcludedImage.details`.

## Measured Separation (ORB 320 px, `nfeatures=500`, CLAHE)
- `temp_similar_images` positive pairs (A–J): **28 to 329 inliers** (all 12/12 detected; hardest pair A = 28, burst J = 74, crops F/G = 167–202).
- `temp_similar_images` cross-group negative pairs: **max 5 inliers**.
- `tests/sample_images` distinct-photo pairs: **max 5 inliers** (exact duplicates = 456–468).
- Synthetic transforms on `tests/sample_images/wiki_jennifer_aniston_2008.jpg`: rotations 1°–15° yield 199–342 inliers; crops 2%–25% yield 26–266 inliers; color/gamma shifts yield 404–414 inliers.

## Steps
1. Update `src/face_movie/check_images/check_images.py` with `compute_orb_features`, `compute_geometric_inliers`, and the two-stage duplicate check inside `check_and_process_images`.
2. Add tests in `tests/test_framing_and_qa.py` covering rotated, cropped, color-shifted duplicates, distinct photos, and tiny/flat images.
3. Verify against `temp_similar_images` (12/12 positives caught, 0 cross-group false positives) and run `uv run pytest` and `uv run ruff check`.
4. Append an ADR entry to `DECISIONS.md`.
