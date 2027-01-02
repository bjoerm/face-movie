"""Tests for filtering LiteRT/TFLite C++ INFO stderr chatter while preserving warnings/errors."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from face_movie.check_images.landmarks import _is_litert_noise_line

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "face_landmarker.task"


@pytest.mark.parametrize(
    "line",
    [
        "INFO: [environment.cc:36] Creating LiteRT environment with options",
        "INFO: [accelerator_registry.cc:54] RegisterAccelerator: ptr=00000229B2AE0480, name=CpuAccelerator",
        "INFO: [accelerator_registry.cc:43] DestroyAccelerator: ptr=0000025A31083150, name=CpuAccelerator",
        "INFO: [cpu_registry.cc:75] XNNPACK CPU accelerator registered.",
        "INFO: [compiled_model.cc:1277] Flatbuffer model initialized directly from incoming litert model.",
        "INFO: Created TensorFlow Lite XNNPACK delegate for CPU.",
        "INFO:",
        "INFO: INFO: [environment.cc:36] Creating LiteRT environment with options",
        "[accelerator_registry.cc:54] RegisterAccelerator: ptr=000001C06C28CE30, name=CpuAccelerator",
        (
            "INFO: [compiled_model.cc:1277] Flatbuffer model initialized directly from incoming litert model."
            "INFO: [compiled_model.cc:1277] Flatbuffer model initialized directly from incoming litert model."
        ),
        (
            "INFO: [accelerator_registry.cc:54] RegisterAccelerator: ptr=00000175504FB4E0, name=CpuAccelerator"
            "INFO: [cpu_registry.cc:75] XNNPACK CPU accelerator registered."
        ),
    ],
)
def test_known_litert_info_lines_are_suppressed(line: str) -> None:
    assert _is_litert_noise_line(line) is True


@pytest.mark.parametrize(
    "line",
    [
        "",
        "   ",
        "WARNING: Failed to initialize GPU delegate, falling back to CPU.",
        "ERROR: [compiled_model.cc:123] Corrupt flatbuffer model.",
        "INFO: [custom.cc:42] Unexpected diagnostic message",
        "ERROR: [environment.cc:36] Creating LiteRT environment with options",
        "INFO: [environment.cc:36] Creating LiteRT environment with optionsWARNING: something wrong",
        "Traceback (most recent call last):",
    ],
)
def test_warnings_errors_and_other_lines_are_preserved(line: str) -> None:
    assert _is_litert_noise_line(line) is False


def _clean_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTEST_CURRENT_TEST", None)
    return env


@pytest.mark.skipif(not MODEL_PATH.is_file(), reason="MediaPipe face_landmarker.task model not present")
def test_subprocess_detector_hides_info_but_keeps_warning() -> None:
    script = (
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "from face_movie.check_images.landmarks import LandmarkDetector\n"
        f"det = LandmarkDetector(Path({str(MODEL_PATH)!r}))\n"
        "os.write(2, b'WARNING: test warning from fd2\\n')\n"
        "os.write(2, b'ERROR: test error from fd2\\n')\n"
        "det.close()\n"
        "time.sleep(0.1)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=_clean_env(),
        check=False,
    )
    assert proc.returncode == 0, f"Unexpected exit code {proc.returncode}: stderr={proc.stderr!r}"
    assert "Creating LiteRT environment" not in proc.stderr
    assert "RegisterAccelerator" not in proc.stderr
    assert "XNNPACK CPU accelerator registered" not in proc.stderr
    assert "Flatbuffer model initialized" not in proc.stderr
    assert "Created TensorFlow Lite XNNPACK delegate" not in proc.stderr
    assert "DestroyAccelerator" not in proc.stderr
    assert "WARNING: test warning from fd2" in proc.stderr
    assert "ERROR: test error from fd2" in proc.stderr


@pytest.mark.skipif(not MODEL_PATH.is_file(), reason="MediaPipe face_landmarker.task model not present")
def test_multiprocess_pool_exits_cleanly_without_info_spam() -> None:
    script = (
        "import concurrent.futures, os, time\n"
        "from pathlib import Path\n"
        "from face_movie.check_images.landmarks import LandmarkDetector\n"
        "def _init_and_close(model_path):\n"
        "    d = LandmarkDetector(Path(model_path))\n"
        "    os.write(2, b'WARNING: worker warning\\n')\n"
        "    d.close()\n"
        "    time.sleep(0.1)\n"
        "    return os.getpid()\n"
        "if __name__ == '__main__':\n"
        "    with concurrent.futures.ProcessPoolExecutor(max_workers=4) as ex:\n"
        f"        res = list(ex.map(_init_and_close, [{str(MODEL_PATH)!r}] * 8))\n"
        "    assert len(res) == 8\n"
    )
    # Write a tiny temp module because Windows spawn requires importable target functions.
    import tempfile

    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tmp:
        tmp.write(script)
        tmp_path = tmp.name
    try:
        proc = subprocess.run(
            [sys.executable, tmp_path],
            capture_output=True,
            text=True,
            env=_clean_env(),
            check=False,
        )
    finally:
        os.remove(tmp_path)

    assert proc.returncode == 0, f"Unexpected exit code {proc.returncode}: stderr={proc.stderr!r}"
    assert "Creating LiteRT environment" not in proc.stderr
    assert "RegisterAccelerator" not in proc.stderr
    assert "Flatbuffer model initialized" not in proc.stderr
    assert "Created TensorFlow Lite XNNPACK delegate" not in proc.stderr
    assert "WARNING: worker warning" in proc.stderr


@pytest.mark.skipif(not MODEL_PATH.is_file(), reason="MediaPipe face_landmarker.task model not present")
def test_single_worker_tqdm_works_with_filter_installed() -> None:
    script = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from tqdm import tqdm\n"
        "from face_movie.check_images.landmarks import LandmarkDetector\n"
        f"det = LandmarkDetector(Path({str(MODEL_PATH)!r}))\n"
        "for _ in tqdm(range(5), desc='Checking images', unit='img'):\n"
        "    pass\n"
        "det.close()\n"
        "time.sleep(0.1)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=_clean_env(),
        check=False,
    )
    assert proc.returncode == 0, f"Unexpected exit code {proc.returncode}: stderr={proc.stderr!r}"
    assert "Checking images" in proc.stderr
    assert "Creating LiteRT environment" not in proc.stderr
    assert "RegisterAccelerator" not in proc.stderr
    assert "DestroyAccelerator" not in proc.stderr
