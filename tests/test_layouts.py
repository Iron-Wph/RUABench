"""Load local suites through the CLI without Isaac Sim or a policy service."""

import hashlib
import json

from ruabench.runner.evaluation.launcher import main


def test_suite_loads_public_layout_directory(tmp_path, capsys):
    robot = "panda_gripper"
    folder = tmp_path / robot
    layout_file = folder / "layouts/C-TR-01/home/0.json"
    layout_file.parent.mkdir(parents=True)
    version = {"embodiments": {robot: {"manifest": f"{robot}/manifest.json"}}}
    (tmp_path / "version.json").write_text(json.dumps(version))

    layout = dict(
        schema="eval_layout.v2",
        task_id="C-TR-01",
        layout_id="sample",
        source_seed=42,
        scene="home",
        embodiment=robot,
    )
    data = json.dumps(layout).encode()
    layout_file.write_bytes(data)
    row = dict(
        task="C-TR-01",
        layout_id="sample",
        seed=42,
        scene="home",
        layout_index=0,
        path="layouts/C-TR-01/home/0.json",
        sha256=hashlib.sha256(data).hexdigest(),
    )
    (folder / "manifest.json").write_text(
        json.dumps(dict(schema="layout-table.v1", embodiment=robot, trials=[row]))
    )

    main(
        ["agent", "rpent", "--suite", str(tmp_path), "--output", str(tmp_path / "out"), "--dry-run"]
    )
    [command] = json.loads(capsys.readouterr().out)
    assert command[command.index("--layout") + 1] == str(layout_file)
