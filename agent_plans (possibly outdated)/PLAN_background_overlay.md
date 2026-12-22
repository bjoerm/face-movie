This was already implemented in 2026-12-18

# Implementation Plan: Stacked Background Overlay + Photo Border

Scope: replace the per-photo blurred background fill with an accumulating canvas, and add a configurable
white border around every photo. No changes to face alignment, QA filtering, or metadata reading.

## 1. Current behaviour (baseline)

- [`render_aligned_frame()`](src/face_movie/generate_video/framing.py) warps each photo onto the video canvas
  and fills every uncovered pixel with a **blurred copy of that same photo**
  ([`_build_blurred_background()`](src/face_movie/generate_video/framing.py)), darkened by 0.85.
- Consequence: each output frame is self-contained. Only the current photo is ever visible; nothing from
  previous photos remains.
- `background = "blurred" | "black"` in `[framing]` selects that fill; `"black"` already exists.
- If the warped photo covers the whole canvas (`mask == 255` everywhere), the function returns early.
- [`create_face_movie()`](src/face_movie/generate_video/generate_video.py) pre-renders one independent frame
  per photo into `aligned_frames`, then crossfades between those frames in `make_frame()`.
- Photos have no border at all.

## 2. Target behaviour

1. The canvas starts **black** for the first photo.
2. Frames accumulate: after photo *i* is rendered, its pixels stay on the canvas, so photo *i+1* is drawn
   on top of the result of photo *i*. Uncovered areas therefore show parts of one or more previous photos
   (and their borders).
3. Every photo gets a white frame **outside** its own edges, default 10 px, configurable down to 0 (off).

## 3. Design decisions (please confirm these)

| # | Decision | Chosen option | Alternative |
|---|---|---|---|
| D1 | Old `blurred` fill | **Keep it as an opt-out** via new `stack_previous_photos = false`; default is the new stacking behaviour | Delete `blurred` entirely (breaking change for existing `config.toml`) |
| D2 | Look of previous photos in the background | **Uniformly dimmed** by a configurable factor (`background_dim`, default `0.75`), applied once at render time so it does **not** compound per photo | Show them at full brightness / blur them as well |
| D3 | Border geometry | **Constant output-space width** that follows the warped (rotated/scaled) photo quad | Axis-aligned bounding box (wrong for rotated photos); border baked into the source image (width would scale with the zoom factor) |
| D4 | Transitions | **Keep crossfade unchanged** — it now blends the current photo onto the accumulated canvas | Remove transitions |
| D5 | Border default | **10 px** in `config.toml`, `0` disables | Default `0` (off) |
| D6 | Border colour | Fixed **white** (not configurable) | Add `photo_border_color` |

Note: the request mentions `option.toml`; this repository uses [`config.toml`](config.toml). The new options
go there.

## 4. Rendering model

Per photo *i* (chronological order), with `canvas` persisting across photos:

```mermaid
flowchart LR
    A["canvas (accumulated, full brightness)"] --> B["background = canvas * background_dim"]
    B --> C["draw white border polygon (expanded quad)"]
    C --> D["composite warped photo i over its mask"]
    D --> E["frame i"]
    E --> F["canvas = canvas with photo i + border composited (full brightness)"]
    F --> A
```

Two canvases are kept:

- `history` — accumulated photos and borders at full brightness (source of truth for later frames).
- `background` — `history * background_dim`, used only for compositing the current frame, so dimming is
  applied once per frame and never accumulates across photos.

Frame *i* = `background` + border + warped photo *i*. Crossfade logic in `make_frame()` stays as it is.

## 5. Border geometry (constant width, follows the warped quad)

The transform is a similarity transform (rotation + uniform scale + translation), so the warped photo is a
rotated rectangle. Steps:

1. Warp the four source corners with the existing 2x3 matrix to get quad corners `p0..p3`.
2. Expand the quad outward by `w` px: offset each corner along the two adjacent edge directions
   (miter join) to get the outer quad.
3. `cv2.fillConvexPoly` the outer quad with white onto the frame.
4. Composite the warped photo (its own mask) on top — the inner half of the white fill is covered, so
   exactly `w` px of white remain visible outside the photo edge.
5. `w == 0` → skip steps 3–4 border work entirely.

Edge cases: `w` is clamped so the border never exceeds a small fraction of the canvas; if the photo already
covers the whole canvas, the border is simply not visible.

## 6. Code changes

### 6.1 `src/face_movie/pydantic_models/pydantic_models.py` (`FramingConfig`)

- `background: Literal["blurred", "black"]` → semantics documented as "initial canvas fill / fill used when
  stacking is disabled". Default becomes `"black"`.
- New fields:
  - `stack_previous_photos: bool = True`
  - `background_dim: float = 0.75` (`ge=0.0, le=1.0`)
  - `photo_border_width: int = 10` (`ge=0`)

### 6.2 `src/face_movie/generate_video/framing.py`

- Remove the `np.all(mask == 255)` early return from the compositing path (it must not skip accumulation).
- Split the current monolithic function into:
  - `render_photo_layer(image_rgb, landmarks, target_w, target_h, mode, face_margin) -> (rgb, mask)`
    (existing warp code, no background logic).
  - `expanded_photo_quad(matrix, iw, ih, border_width) -> np.ndarray` of 4 outer corners.
  - `composite_photo_on_canvas(canvas_rgb, layer_rgb, layer_mask, border_width, dim) -> frame_rgb`
    (dim background, white border fill, photo composite; also returns the updated full-brightness canvas).
- Keep `render_aligned_frame()` as a thin wrapper with the old signature/behaviour (single photo on
  `blurred`/`black` background) so `stack_previous_photos = false` and existing tests keep working.
- Keep `_build_blurred_background()` unchanged (used only in the non-stacking path).

### 6.3 `src/face_movie/generate_video/generate_video.py`

- In the per-photo loop of `create_face_movie()`:
  - `stack_previous_photos = true` → use the accumulating canvas path (first frame on black or blurred
    initial canvas, then per §4).
  - `false` → call the existing `render_aligned_frame()` wrapper (current behaviour).
- `save_aligned_images` continues to save the rendered frame *i* (now including its background and border).

### 6.4 `config.toml`

Add under `[framing]` (English comments, per repository guidelines):

```toml
mode = "preserve"
background = "black"                 # Initial canvas fill (also the fill when stacking is disabled).
stack_previous_photos = true         # Keep previous photos on the canvas instead of clearing it.
background_dim = 0.75                # Dimming factor for accumulated background photos (0.0 = black).
photo_border_width = 10              # White frame outside each photo, in output pixels (0 = off).
```

### 6.5 Docs

- [`README.md`](README.md): one line in "Configuration & Prerequisites" that `[framing]` now controls
  background stacking and the photo border (details stay inline in `config.toml`).
- `AGENT_TASKS_FACE_MOVIE.md` config snippet: update the `[framing]` block to match.

## 7. Tests

In [`tests/test_framing_and_qa.py`](tests/test_framing_and_qa.py):

- `test_preserve_vs_face_crop_and_blurred_background` — keep, since the non-stacking wrapper stays intact.
- New `test_stacked_background_keeps_previous_photo`: two photos with different face positions; assert that
  pixels outside photo 2's quad still match photo 1's colours (dimmed), not black.
- New `test_photo_border_drawn_outside_photo`: with `photo_border_width=10`, sample a pixel just outside the
  warped photo edge → white; just inside → photo colour.
- New `test_photo_border_zero_disables_frame`: `photo_border_width=0` → no white ring.
- New `test_background_dim_does_not_compound`: with three photos, the visible area of photo 1 in frame 3 has
  the same dimmed brightness as in frame 2.
- Config validation: `photo_border_width = 0` accepted, negative rejected; `background_dim` bounds.

In [`tests/test_integration.py`](tests/test_integration.py): extend the existing render test to assert the
output video is produced with the new defaults (stacking + border) without errors.

## 8. Validation commands

```bash
uv run pytest
uv run ruff check
uv run face-movie --dry-run
uv run face-movie            # then inspect output/face_movie.mp4
```

Visual check: `save_aligned_images = true` and inspect a few PNGs from `output/aligned/` to confirm the
border width and the visibility of previous photos.

## 9. Risks / open points

- **Performance:** Gaussian blur is gone from the default path, so rendering should get *faster*; the
  accumulating canvas adds one full-canvas multiply per photo (negligible).
- **Very different zoom levels:** with `background_dim` close to 1.0, old photos may compete with the current
  one. Default `0.75` is a starting value — please confirm the strength you want.
- **`face_crop` mode:** the crop usually covers the whole canvas, so stacking and the border are effectively
  invisible there. No special handling planned.
- **Border on rotated photos:** miter corners are computed analytically; slight visual artefacts are possible
  for extreme roll angles (up to `max_roll_deg = 35`).
- **Backwards compatibility:** default `background` changes from `"blurred"` to `"black"`. Existing
  `config.toml` files that pin `background = "blurred"` keep working but now mean "initial canvas is blurred".

## 10. Out of scope

Parallelising the image-checking stage, digiKam DB import, repository tidying, and the general German→English
translation pass (separate items in [`NEXT_STEPS_202612.md`](NEXT_STEPS_202612.md)).
