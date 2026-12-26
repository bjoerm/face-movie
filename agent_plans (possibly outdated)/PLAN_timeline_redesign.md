# Plan: Modern Timeline Redesign (`minimal` / `minimal_ticks`)

## Goal
Redesign the bottom-edge video timeline overlay so it looks modern, clean, and unobtrusive at 2–4 photos/second while keeping its current size, bottom position, real-time calendar-year axis, and fast cached compositing (ADR Id 9).

## Approach
1. **Configuration (`pydantic_models.py`, `config.toml`)**
   - Add `style: Literal["minimal", "minimal_ticks"] = "minimal"` to `TimelineConfig`.
     - `"minimal"`: soft bottom gradient scrim, rounded translucent track, crisp warm-white progress bar, refined dot playhead with soft halo, modern antialiased TrueType labels with subtle drop shadow, and subtle calendar ticks controlled by `tick_mode`.
     - `"minimal_ticks"`: same base as `"minimal"`, plus subtle vertical photo density tick marks along the track at each photo's exact capture date position (rendered once into the cached static layer).
   - Update default colors to a refined monochrome palette (`background_color = "#0b0e13"`, `background_opacity = 0.62`, `axis_color = "#e2e8f0"`, `progress_color = "#f8fafc"`, `marker_color = "#f8fafc"`, `label_color = "#e5e7eb"`).
   - Keep all existing keys and `0`-means-auto-derive sizing semantics for full backwards compatibility.

2. **Renderer (`src/face_movie/generate_video/timeline.py`)**
   - Replace `cv2.FONT_HERSHEY_SIMPLEX` with a Pillow TrueType sans-serif loader (common system fonts with safe fallback to Pillow default / OpenCV Hershey) and exact `getbbox`/`getlength` width measurement.
   - Replace the flat hard-edged rectangle background with a smooth vertical gradient scrim (ease-in ramp from transparent at the top to `background_opacity` at the bottom, with gentle horizontal feathering inside the band ROI when the band is narrower than the frame).
   - Draw a rounded-cap translucent track and subtle calendar ticks into the cached static layer.
   - When `style == "minimal_ticks"`, draw subtle density tick marks at every photo's capture position into the cached static layer (alpha-accumulated and capped so clusters brighten gently).
   - Draw a subtle soft drop shadow under the labels for readability over bright photo borders.
   - Draw the live progress bar with rounded caps and the playhead as a thin vertical hairline plus a crisp dot with a soft precomputed radial halo.

3. **Tests & ADR (`tests/test_timeline.py`, `DECISIONS.md`)**
   - Update color assertions in `tests/test_timeline.py` to match the new defaults.
   - Add tests verifying:
     - `style` validation and default (`"minimal"` vs `"minimal_ticks"`).
     - Gradient scrim fades from transparent near the top to opaque near the bottom.
     - `minimal_ticks` differs visually from `minimal` in the static layer while keeping per-frame ROI isolation.
   - Append ADR Id 12 to `DECISIONS.md`.

4. **Verification**
   - Note: In this worktree sandbox without internet access, check if an existing Python environment is available; run `pytest` and `ruff` if available, otherwise run static syntax/import verification.
