"""FR-4.17 (issue #168): run only the named spec files for a quick round; never a full pass."""
import json
import shutil
from pathlib import Path

import pytest

from addon_forge import cli, mcp_server, spec_cache
from addon_forge.headless import run_specs

ROOT = Path(__file__).resolve().parents[1]
SECOND = """test("a second file runs only when named", function()
    expect(1).toEqual(1)
end)
"""


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """examples/ForgeExample with a second spec file, run from a checkout-like folder."""
    addon = tmp_path / "examples" / "ForgeExample"
    shutil.copytree(ROOT / "examples" / "ForgeExample", addon)
    shutil.copy(ROOT / "examples" / "forge-example-scenario.json", tmp_path / "examples")
    (addon / "tests" / "second.spec.lua").write_text(SECOND, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return addon


def _specs(result):
    return {run["spec"] and Path(run["spec"]).name for run in result["runs"]}


def test_only_the_named_files_run_in_both_worlds_with_the_smoke_run(workspace):
    full = run_specs(workspace)
    assert _specs(full) == {None, "layout.spec.lua", "second.spec.lua"} and "subset" not in full
    for name in ("second", "second.spec.lua"):
        result = run_specs(workspace, files=[name])
        assert result["status"] == "passed" and result["subset"] == ["second.spec.lua"]
        assert _specs(result) == {None, "second.spec.lua"}
        assert sorted(r["locale"] for r in result["runs"] if r["spec"]) == ["deDE", "enUS"]
        assert "subset" in result["note"].lower() and "not a full" in result["note"].lower()
        assert result["specs"] == 1


def test_an_unknown_file_fails_and_lists_the_spec_files(workspace):
    with pytest.raises(ValueError) as error:
        run_specs(workspace, files=["nope"])
    assert "layout.spec.lua" in str(error.value) and "second.spec.lua" in str(error.value)
    for bad in ("../layout", "tests/layout.spec.lua", ""):
        with pytest.raises(ValueError):
            run_specs(workspace, files=[bad])


def test_a_subset_is_never_stored_as_the_gates_passing_result(tmp_path, workspace):
    addon = workspace
    record = spec_cache.record_path(addon)
    spec_cache.offline_gate(addon, run=lambda a: run_specs(a, files=["second"]), roots=(), listed=())
    assert not record.exists()
    full = spec_cache.offline_gate(addon, run=run_specs, roots=(), listed=())
    assert full["status"] == "passed" and record.is_file()
    # A planted subset record never counts as the gate's pass.
    key = spec_cache.fingerprint(addon, (), ())
    record.write_text(json.dumps({"fingerprint": key, "result": run_specs(addon, files=["second"])}),
                      encoding="utf-8")
    calls = []
    spec_cache.offline_gate(addon, run=lambda a: calls.append(a) or run_specs(a), roots=(), listed=())
    assert calls == [addon]


def test_the_cli_spec_and_test_commands_take_files_and_say_subset(workspace, capsys, monkeypatch):
    assert cli.main(["spec", "ForgeExample", "--file", "second"]) == 0
    out = capsys.readouterr().out
    assert "second.spec.lua" in out and "layout.spec.lua" not in out and "subset" in out.lower()
    assert cli.main(["spec", "ForgeExample", "--file", "nope"]) != 0
    captured = capsys.readouterr()
    assert "layout.spec.lua" in captured.out + captured.err
    assert cli.main(["test", "ForgeExample", "--file", "second", "--file", "layout"]) == 0
    out = capsys.readouterr().out
    assert "subset" in out.lower() and "2. Offline specs  ok" in out
    monkeypatch.setattr("addon_forge.browser_session.run_browser_lanes",
                        lambda *a, **k: pytest.fail("a subset ran live plans"))
    assert cli.main(["test", "ForgeExample", "--file", "second", "--live", "--approve-fixtures"]) != 0
    captured = capsys.readouterr()
    assert "--file" in captured.out + captured.err


def test_the_mcp_tools_take_files(workspace):
    schemas = {t["name"]: t["inputSchema"]["properties"] for t in mcp_server.TOOLS}
    assert "files" in schemas["forge_spec"] and "files" in schemas["forge_test"]
    forge = mcp_server.Forge(workspace.parent, workspace.parent.parent / "forge.toml", allow_fixtures=False)
    spec = forge.forge_spec("ForgeExample", files=["second"])
    assert spec["subset"] == ["second.spec.lua"] and _specs(spec) == {None, "second.spec.lua"}
    test = forge.forge_test("ForgeExample", files=["second"])
    assert test["status"] == "passed" and test["specs"]["subset"] == ["second.spec.lua"]
    json.dumps(test)
    assert "subset" not in forge.forge_test("ForgeExample")["specs"]
    with pytest.raises(ValueError):
        forge.forge_spec("ForgeExample", files="second")   # a list, not a string
