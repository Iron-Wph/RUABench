"""Load local suites through the CLI without Isaac Sim or a policy service."""

import hashlib
import json

import pytest

from ruabench.runner.evaluation.launcher import main
from ruabench.runner.evaluation.run.layouts import load_layout_source, suite_asset_source


@pytest.mark.parametrize("legacy", [False, True])
def test_suite_resolves_paths_relative_to_manifest(tmp_path, capsys, legacy):
    robot = "panda_gripper"
    folder = tmp_path / ("embodiments" if legacy else "") / robot
    folder.mkdir(parents=True)
    manifest = folder / "manifest.json"
    entry = {} if legacy else {"manifest": manifest.relative_to(tmp_path).as_posix()}
    version = {"embodiments": {robot: entry}}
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
    (folder / "sample.json").write_bytes(data)
    row = dict(
        task="C-TR-01",
        layout_id="sample",
        seed=42,
        scene="home",
        layout_index=0,
        path="sample.json",
        sha256=hashlib.sha256(data).hexdigest(),
    )
    manifest.write_text(json.dumps(dict(schema="layout-table.v1", embodiment=robot, trials=[row])))

    main(
        ["agent", "rpent", "--suite", str(tmp_path), "--output", str(tmp_path / "out"), "--dry-run"]
    )
    [command] = json.loads(capsys.readouterr().out)
    assert command[command.index("--layout") + 1] == str(folder / "sample.json")


def test_manifest_cannot_escape_suite(tmp_path):
    version = {"embodiments": {"panda_gripper": {"manifest": "../outside.json"}}}
    (tmp_path / "version.json").write_text(json.dumps(version))
    with pytest.raises(ValueError, match="escapes root"):
        load_layout_source(local_layouts=tmp_path, embodiment="panda_gripper")


def test_public_realtime_assets_preserve_other_pins():
    capture = "f4e09489ec7f995d6ed0eed497cd2369a61e51de"
    version = {"release": "layout_public", "assets": {"revision": capture}}
    assert (
        suite_asset_source(version, mode="realtime")[1]
        == "e6ad67b417569b136fef427977d16d9375138528"
    )
    assert suite_asset_source(version, mode="offline")[1] == capture
    version["assets"]["revision"] = "custom-revision"
    assert suite_asset_source(version, mode="realtime")[1] == "custom-revision"
