# Plan: Make the "Rendering ..." stage observable and parallel

## 1. Question

The console prints `Rendering 936 images -> ... (70.18s @ 30 fps)...` and then stays silent for minutes.
Does that step also pre-process the photos (rotate, crop, scale), and can the work be spread over several CPU cores?

## 2. What the stage actually does (measured, `temp/bench_render_result.json`)

`create_face_movie()` is one function that contains three very different sub-steps. Measured on 390 accepted
photos at 1200x1600 @ 30 fps:

| Sub-step | Cost | Share |
| --- | --- | --- |
| `decode_upright_rgb` (JPEG decode + EXIF transpose) | 51.4 s | 31 % |
| `render_photo_layer` (similarity warp of the full-res photo) | 8.2 s | 5 % |
| `render_stacked_frame` (canvas dim + border + composite, twice per photo) | 61.5 s | 38 % |
| `TimelineOverlay.apply` | 3.3 s | 2 % |
| `write_videofile` (frame callbacks + ffmpeg/libx264) | 39.2 s | 24 % |
| **total** | **163.6 s** | |

So yes: the step includes the photo pre-processing (decode, EXIF rotation, rotate/scale/translate onto the
canvas), and that pre-processing is the dominant cost - 60 % of the stage is per-photo CPU work that never
touches ffmpeg. Nothing was printed and nothing was parallelized.

## 3. Approach

### 3.1 Split the stage into three named sub-steps, each with its own tqdm bar

1. `Preparing photo layers` - decode + EXIF upright + similarity warp onto the canvas.
2. `Compositing stacked canvas` - the sequential canvas accumulation.
3. `Encoding video (ffmpeg)` - moviepy/libx264 with its own progress bar.

A short timing table for the stage is printed at the end.

### 3.2 Parallelize sub-step 1 over the CPU cores

Sub-step 1 is per-photo and order-independent, so it runs in a `ProcessPoolExecutor` reusing
`performance.cpu_workers` (same pattern and fallback as the checking stage). Only the file path, the four
landmarks and the geometry parameters cross the process boundary; the worker returns the already canvas-sized
layer + mask, so the full-resolution photo never travels through the pipe.

Memory: a canvas-sized layer + mask is ~7.7 MB per photo, so 936 photos cannot be held at once. The stage
therefore works in batches sized from a memory budget: prepare a batch in parallel, composite it into the
canvas, free it. The canvas accumulation is inherently sequential and stays in the parent.

### 3.3 Make the sequential compositing cheap (sub-step 2)

`render_stacked_frame` currently runs ~20 float32 passes over the canvas per photo (two full
`astype(float32)` composites plus a dimming pass). Replace them with:

* `cv2.LUT` for the dimming (a 256-entry table built with the same truncation as `astype(np.uint8)`),
* one `np.copyto` for the mask interior (`mask == 255`, where the old float blend is exact anyway),
* a float blend restricted to the anti-aliased mask boundary (`0 < mask < 255`),
* all of it clipped to the warped photo's bounding box.

Pixel output stays identical: for `mask == 255` and `mask == 0` the old float formula degenerates to an
exact copy, and the boundary pixels use the same formula.

### 3.4 Cheaper frame callbacks (sub-step 3)

* Cache the timeline-composited display frame per photo, so the ~840 identical hold frames are free instead
  of a copy plus an overlay each.

## Measured outcome (2026-12-24)

* `tests/test_zz_micro_framing.py` at 1200x1600: naive composite 116 ms -> shipped 25.7 ms per stacked frame
  (4.5x), `max diff 0` on both frame and canvas.
* `tests/test_zz_profile_render.py` with the real `config.toml` (189 accepted photos, 1200x1600@30fps):
  `layers 15.0s | canvas 6.4s | encode 21.9s | total 43.4s`, layer prep on 15 worker processes.
* Timeline `apply` calls drop from one per frame to one per photo plus one per crossfade frame (1180 instead
  of ~2835 for that run).
* Console now prints `[1/3]`/`[2/3]`/`[3/3]` stage lines, a tqdm bar per sub-step, moviepy's encode bar, and
  the `layers | canvas | encode | total` timing line.
* Crossfade with `cv2.addWeighted` (one fused SIMD pass) instead of two `astype(float32)` allocations plus
  clip. Rounding differs by at most 1/255 per channel from numpy's truncation.
* `logger="bar"` so ffmpeg's progress is visible.

### 3.5 New knob: `[video] encode_preset`

`preset="medium"` was hardcoded. It becomes configurable (default `medium`, so nothing changes) with a
comment that `fast`/`veryfast` trade a little file size for a much faster encode.

## 4. Files

* `src/face_movie/generate_video/layers.py` (new) - `PhotoLayer`, serial + pooled layer preparation, batched iterator.
* `src/face_movie/generate_video/framing.py` - fast dim/composite helpers, bbox clipping.
* `src/face_movie/generate_video/generate_video.py` - three sub-steps, tqdm bars, stage timings, frame cache, `show_progress`.
* `src/face_movie/pydantic_models/pydantic_models.py` - `video.encode_preset`, broadened `performance.cpu_workers` description.
* `config.toml` - document the new option and the widened meaning of `cpu_workers`.
* `DECISIONS.md` - two entries (pooled layer preparation, integer compositing).
* `tests/test_framing_and_qa.py`, `tests/test_integration.py` - compositing equivalence, pooled == serial layers.

## 5. Explicitly not doing

* No `Image.draft()` / thumbnail pre-decode: it is lossy and would change which photos are accepted (already
  rejected in `DECISIONS.md` Id 5).
* No parallel canvas compositing: the canvas chain is a real sequential dependency.
* No global end-of-run performance overview - that is a separate item in `NEXT_STEPS_202612.md`.
