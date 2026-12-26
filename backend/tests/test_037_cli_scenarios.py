from __future__ import annotations

from pathlib import Path

from studio_backend import cli_scenarios


def test_core_scenario_passes(tmp_path: Path) -> None:
    report = cli_scenarios.run_scenarios(["core"], work_dir=tmp_path / "scenarios", keep=True)
    names = {item["name"]: item for item in report["checks"]}
    assert report["ok"], report["failed"]
    for name in ("health_ok", "project_created", "room_created", "message_roundtrip", "terminal_echo", "files_listed", "memory_saved", "task_board_roundtrip", "events_stream", "status_truth", "settings_roundtrip"):
        assert name in names, sorted(names)
        assert names[name]["ok"], names[name]
    assert (tmp_path / "scenarios" / "scenario-report.json").is_file()


def test_unknown_scenario_is_reported_as_a_failed_check(tmp_path: Path) -> None:
    report = cli_scenarios.run_scenarios(["does-not-exist"], work_dir=tmp_path / "scenarios-2", keep=True)
    assert report["ok"] is False
    assert "scenario_does-not-exist_exists" in report["failed"]
