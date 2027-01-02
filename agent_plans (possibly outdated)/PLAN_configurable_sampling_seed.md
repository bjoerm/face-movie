# Plan: Configurable Quarter Sampling Seed

## Goal
Change `_QuarterSampler` from a fixed SHA-256 seed to a configurable `quality.sampling_seed` option that defaults to random on each run (`"none"` / `None`), while allowing a fixed integer seed for reproducible runs.

## Changes
1. `src/face_movie/pydantic_models/pydantic_models.py`
   - Add `sampling_seed: int | None = Field(default=None, ...)` to `QualityConfig` with a validator accepting `None`, `"none"`, `"null"`, `"random"`, `""` as `None`, or an integer seed.
2. `src/face_movie/check_images/check_images.py`
   - Update `_QuarterSampler.__init__` to use `random.Random(config.quality.sampling_seed)` (which is system-seeded / truly random when `None`, and deterministic when an integer is given).
   - Remove the unused `_sampling_seed()` helper (and unused `hashlib` import if no longer used elsewhere in `check_images.py`).
3. `config.toml`
   - Add `sampling_seed = "random"` under `[quality]` with an explanatory comment.
4. `DECISIONS.md`
   - Append Id 17 documenting this refinement of Id 6.
5. `tests/test_sampling_seed.py`
   - Verify `sampling_seed` parsing (`"random"`, `"none"`, `""`, `None`, integer).
   - Verify fixed seed produces identical ordering and `None` produces distinct shuffles across pools.

## Verification
- `uv run pytest tests/test_sampling_seed.py tests/test_digikam_db.py`
- `uv run ruff check src/face_movie/pydantic_models/pydantic_models.py src/face_movie/check_images/check_images.py tests/test_sampling_seed.py`
