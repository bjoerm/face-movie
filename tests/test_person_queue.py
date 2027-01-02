"""Tests for person name queue support ([person].name as list[str])."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from face_movie.main import main
from face_movie.pydantic_models.pydantic_models import PersonConfig


def test_person_config_single_name() -> None:
    cfg = PersonConfig(name="  Jennifer   Aniston ")
    assert cfg.name == "Jennifer Aniston"
    assert cfg.target_names() == ["Jennifer Aniston"]


def test_person_config_list_deduplicates_and_strips() -> None:
    cfg = PersonConfig(name=["  Jennifer   Aniston ", "Matt LeBlanc", "jennifer aniston"])
    assert cfg.name == ["Jennifer Aniston", "Matt LeBlanc"]
    assert cfg.target_names() == ["Jennifer Aniston", "Matt LeBlanc"]


def test_person_config_rejects_empty_list_or_empty_item() -> None:
    with pytest.raises(ValidationError):
        PersonConfig(name=[])
    with pytest.raises(ValidationError):
        PersonConfig(name=["Jennifer Aniston", "   "])


def test_person_config_exclude_cannot_match_any_queued_name() -> None:
    with pytest.raises(ValidationError):
        PersonConfig(name=["Jennifer Aniston", "Matt LeBlanc"], exclude=["matt leblanc"])


def test_main_runs_queue_consecutively(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo_root = Path(__file__).parent.parent
    sample_dir = Path(__file__).parent / "sample_images"
    model_path = repo_root / "models" / "face_landmarker.task"
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        f"""
[paths]
input_source = "folder"
input_dir = "{sample_dir.as_posix()}"
output_dir = "{(tmp_path / "out").as_posix()}"
recursive = false

[person]
name = ["Jennifer Aniston", "Matt LeBlanc"]

[alignment]
landmark_model_path = "{model_path.as_posix()}"

[metadata]
save_report = false

[performance]
cpu_workers = 1
""",
        encoding="utf-8",
    )
    rc = main(["--config", str(cfg_path), "--dry-run"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "=== Queue [1/2]: Jennifer Aniston ===" in out
    assert "=== Queue [2/2]: Matt LeBlanc ===" in out
    assert "Target person : Jennifer Aniston" in out
    assert "Target person : Matt LeBlanc" in out
