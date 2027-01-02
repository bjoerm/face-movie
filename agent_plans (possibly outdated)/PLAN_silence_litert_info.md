# Plan: Silence LiteRT INFO Spam on Windows While Keeping Warnings and Errors

## Problem
When running `main.py` on Windows, MediaPipe/LiteRT prints dozens of C++-level `INFO:` startup and shutdown messages directly to file descriptor 2 (stderr) in every worker process (and across refill rounds).

In `src/face_movie/check_images/landmarks.py`, `_silence_litert_noise()` was previously bypassed on `sys.platform == "win32"` because temporarily calling `os.dup2(temp_fd, 2)` followed by `os.dup2(real_fd, 2)` and `os.close(temp_fd)` around `FaceLandmarker.create_from_options()` intermittently triggers Windows `0xc0000008` (`STATUS_INVALID_HANDLE`). Stress-testing reproduced this deterministically (~40% crash rate in spawned workers).

## Root Cause
Temporarily swapping `fd 2` to a temp file and closing that temp file leaves LiteRT/Win32 internals holding an invalidated handle on Windows.

## Solution
Replace the Windows bypass with a **one-time per-process stderr pipe filter** (`_install_litert_stderr_filter()`) in `src/face_movie/check_images/landmarks.py`:
- Redirect `fd 2` **once** for the lifetime of the process to the write end of an `os.pipe()` (never closing or swapping it back during `init()`/`close()`).
- Run a daemon reader thread that consumes bytes from the pipe read end, splits on `\n` (and passes `\r` progress-bar updates through immediately so `tqdm` is unaffected), drops lines composed solely of known LiteRT/TFLite `INFO:` chatter (`_LITERT_NOISE_RE`), and forwards every other line (warnings, errors, Python tracebacks, custom logs) verbatim to the duplicated original `stderr` fd.
- Guard installation with a module-level flag so it is idempotent per process, and skip safely if `fd 2` is unavailable (e.g., redirected/no-console environments).
- Handle both isolated and concatenated/interleaved known LiteRT `INFO` fragments on a single line.

## Steps
1. Create this plan document in `agent_plans (possibly outdated)/`.
2. Update `src/face_movie/check_images/landmarks.py`:
   - Add `_is_litert_info_noise(line: str) -> bool` using an updated regex that also handles concatenated known `INFO` fragments on a single line.
   - Implement `_install_litert_stderr_filter()` using a persistent `os.pipe()` + daemon reader thread.
   - Use `_install_litert_stderr_filter()` on Windows (and keep POSIX behavior clean without bypassing).
3. Add targeted tests in `tests/test_litert_stderr_filter.py` verifying:
   - Known LiteRT `INFO` lines (single and concatenated) are suppressed.
   - `WARNING:`, `ERROR:`, and arbitrary stderr lines are preserved.
   - Multi-worker `ProcessPoolExecutor` initialization/closing exits cleanly without `0xc0000008` or `INFO:` spam.
4. Run `uv run pytest` and `uv run ruff check` to verify, and smoke-test `face-movie --dry-run` on `tests/sample_images` with `Jennifer Aniston`.
