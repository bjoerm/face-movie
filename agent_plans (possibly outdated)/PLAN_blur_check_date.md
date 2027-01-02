# Plan: Blur Check Start Date

## Goal
Allow configuring a `YYYY-MM-DD` cutoff date (`quality.blur_check_after`) so that old photos and scanned prints taken before that date are not dropped by `check_blur`, while blurry/out-of-focus faces from that date onwards are still filtered out.

## Changes
1. `src/face_movie/pydantic_models/pydantic_models.py`
   - Import `date` from `datetime`.
   - Add `blur_check_after: date | None = Field(default=None, ...)` to `QualityConfig` with a validator accepting `None`/`"none"`/`"null"`/`""` or a `YYYY-MM-DD` string/date.
2. `src/face_movie/check_images/check_images.py`
   - Gate step 8 (`compute_face_blur_score` + `blur_failed` exclusion) on `q.blur_check_after is None or creation_date.date() >= q.blur_check_after`.
3. `config.toml`
   - Add `blur_check_after = "none"` under `[quality]` with an explanatory comment and `"2005-01-01"` example.
4. `tests/test_blur_check_after.py`
   - Test config parsing (`"none"`, `""`, `"2005-01-01"`, invalid string).
   - Test that a blurry photo dated before `blur_check_after` is accepted while the same photo on/after `blur_check_after` is excluded with `blur_failed`.

## Verification
- `uv run pytest tests/test_blur_check_after.py`
- `uv run ruff check src/face_movie/pydantic_models/pydantic_models.py src/face_movie/check_images/check_images.py tests/test_blur_check_after.py`
