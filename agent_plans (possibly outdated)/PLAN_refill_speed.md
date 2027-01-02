# Plan: Speed up the image-checking refill stage

## Problem
In `digikam_db` mode with quarter sampling enabled, checking slows down severely once the run enters refill rounds:
1. `_run_stage_checks()` creates and tears down a new `ProcessPoolExecutor` on every single round, forcing Windows `spawn` workers to restart and reload the MediaPipe `LandmarkDetector` each time (~2 s overhead per round).
2. `_QuarterSampler.next_batch()` only fetches `min(limit - kept, available)` per open quarter. When only a few photos are still missing, refill rounds send tiny batches (e.g. 2–6 images) while most CPU workers sit idle, causing dozens of sequential rounds.

## Approach
1. **Reuse one `ProcessPoolExecutor` across all checking rounds** in `check_and_process_images()`.
   - Create the executor lazily on the first round when `landmark_detector is None` and `workers > 1` (sized to `min(workers, len(batch))`).
   - Pass the active executor into `_run_stage_checks()` so workers keep their loaded MediaPipe detector alive across round 0 and all refill rounds.
   - Shut the executor down in a `finally:` block after the loop completes.
   - Preserve the `BrokenProcessPool` fallback: if the pool breaks during a round, shut it down, disable parallel mode for remaining rounds, and re-run the failed round serially.
2. **Over-fetch in refill rounds to keep CPU workers saturated** in `_QuarterSampler.next_batch(min_batch=0)`.
   - Round 0 continues to fetch the exact minimum `min(limit - kept, available)` per quarter.
   - Refill rounds (`round_idx >= 1`) pass `min_batch=workers` (when `workers > 1`). After allocating each open quarter's needed count, additional candidates are distributed round-robin across open quarters that still have unused pool items until `total_take >= min_batch` or all open pools are exhausted.
   - Emit each quarter's slice contiguously in pool order so high-rated (4/5 star) photos remain ahead of lower-rated photos.
3. **Preserve exact selection priority when processing over-fetched batches.**
   - Add `_QuarterSampler.is_full(img_raw)`.
   - In the result loop, skip any candidate whose quarter has already reached `limit` before recording `person_matched`, `excluded`, or `accepted` (so surplus candidates never displace higher-rated photos or trigger spurious exclusions).
4. **Update `DECISIONS.md`** with an ADR documenting both changes.
5. **Tests & verification.**
   - Add unit tests in `tests/test_digikam_db.py` covering refill `min_batch` over-fetching, pool-order priority preservation when surplus candidates are returned, and skipping surplus candidates after a quarter is full.
   - Run `uv run pytest` and `uv run ruff check`.
