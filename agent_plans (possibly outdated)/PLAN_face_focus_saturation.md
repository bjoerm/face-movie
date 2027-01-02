# Plan: Face Focus Desaturation

## Evaluation
The existing MediaPipe FaceLandmarker call in `LandmarkDetector.detect_in_region()` already computes all 478 facial landmarks, including the standard 36-point `FACE_OVAL` contour tracing the jawline, chin, cheeks, temples, and forehead. Visually verified on `tests/sample_images/wiki_jennifer_aniston_2008.jpg`, the polygon tightly hugs the actual face rather than a crude rectangle. Reusing these points requires zero additional model inference and zero extra image reads.

## Changes
1. `src/face_movie/check_images/landmarks.py`
   - Define `FACE_OVAL_INDICES` (36 contour points).
   - Add `face_oval: tuple[tuple[float, float], ...] | None = None` to `FaceLandmarksResult`.
   - Extract `face_oval` in upright image pixel coordinates inside `detect_in_region()`.
2. `src/face_movie/pydantic_models/pydantic_models.py`
   - Add `surround_saturation: float = Field(default=1.0, ge=0.0, le=1.0, ...)` to `FramingConfig`. `1.0` keeps normal colors (default, zero extra render cost); lower values (e.g. `0.4`-`0.7`) desaturate the rest of the photo while keeping the face oval in full color.
   - Add `face_oval: list[tuple[float, float]] | None = None` to `ImageRefined`.
3. `src/face_movie/check_images/check_images.py`
   - Forward `face_oval` from `lm_res` to the stage dict and into `ImageRefined`.
4. `src/face_movie/generate_video/framing.py`
   - Add `apply_face_focus_desaturation(layer, mask, face_oval, matrix, surround_saturation)` which warps the `face_oval` polygon through `matrix`, creates a softly feathered float mask (`GaussianBlur` scaled to face width), and reduces saturation outside the mask while leaving the face untouched.
5. `src/face_movie/generate_video/layers.py`
   - Pass `face_oval` in `LayerJob` and call `apply_face_focus_desaturation` when `config.framing.surround_saturation < 1.0` and `job.face_oval` is present.
6. `config.toml`
   - Add `surround_saturation = 1.0` under `[framing]` with explanatory comment.
7. `tests/test_face_focus.py`
   - Verify `surround_saturation = 1.0` is a no-op, `0.0` leaves face center colored while desaturating pixels outside the oval, and `LandmarkDetector` populates a 36-point `face_oval` on a sample image.

## Verification
- `uv run pytest tests/test_face_focus.py`
- `uv run ruff check` on touched files
