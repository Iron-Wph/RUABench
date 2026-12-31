"""Tests for .agents/skills/tasks/check.py and driver.py."""

from __future__ import annotations

import json

from conftest import REPO_ROOT, load_skill_module

route = load_skill_module("_sk_route_t", "route.py")
tasks_check = load_skill_module("_sk_tasks", "tasks/check.py")
tasks_driver = load_skill_module("_sk_tasks_drv", "tasks/driver.py")


def test_repo_catalogue_and_driver():
    findings, mapping = tasks_check.check_catalogue(REPO_ROOT, check_all_yamls=True)
    assert findings == []
    assert "ruabench/task/config/target_selection/pick_parcel_single/task.yaml" in mapping

    cat = tasks_driver.load_catalogue(REPO_ROOT)
    assert len(cat) == 73
    assert tasks_driver.resolve_entry("task 01", cat)["task_id"] == "C-TR-01"
    assert tasks_driver.resolve_entry("C-TR-01", cat)["number"] == 1
    assert tasks_driver.main(["smoke-cmd", "--sha", "a" * 40]) == 0


def test_tasks_check_catches_catalogue_defaults_and_range_errors(tmp_path):
    task_root = tmp_path / "ruabench" / "task"
    cfg_dir = task_root / "config" / "demo"
    fam_dir = task_root / "family"
    cfg_dir.mkdir(parents=True)
    fam_dir.mkdir(parents=True)
    (fam_dir / "impl.py").write_text("class Other:\n    pass\n", encoding="utf-8")
    (cfg_dir / "task.yaml").write_text(
        "task_id: WRONG-ID\n"
        "defaults:\n"
        "  realtime_rendering: rendering/missing.yaml\n"
        "parameters:\n"
        "  required_dwell_s: -0.5\n"
        "  speed_range: [2.0, 1.0]\n"
        "path: /path/to/x\n",
        encoding="utf-8",
    )
    cat = [
        {
            "number": 1,
            "task_id": "DEMO-01",
            "class": "ruabench.task.family.impl:MissingTask",
            "config": "config/demo/task.yaml",
            "source_task_id": "NO-SUCH-TASK",
        },
        {
            "number": 1,
            "task_id": "DEMO-01",
            "class": "ruabench.task.family.impl:MissingTask",
            "config": "config/demo/task.yaml",
        },
    ]
    (task_root / "catalogue.json").write_text(json.dumps(cat), encoding="utf-8")

    bad, bad_map = tasks_check.check_catalogue(tmp_path, check_all_yamls=True)
    messages = "\n".join(str(f) for f in bad)
    assert "duplicate task number" in messages
    assert "duplicate task_id 'DEMO-01'" in messages
    assert "missing sibling language.yaml" in messages
    assert "not defined at module scope" in messages
    assert "source_task_id 'NO-SUCH-TASK'" in messages
    assert "expected task_id 'DEMO-01'" in messages
    assert "tasks/defaults-ref" in messages
    assert "required_dwell_s must be positive" in messages
    assert "speed_range has min > max" in messages

    sel = route.Selection(
        "main",
        (route.Change("A", "ruabench/task/config/demo/task.yaml"),),
        all_lines=False,
    )
    assert any(
        f.rule == "tasks/placeholder"
        for f in tasks_check.check_changed_yamls(sel, bad_map, root=tmp_path)
    )
