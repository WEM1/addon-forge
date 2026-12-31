"""The summary names spec files that did not load, and says why (REQUIREMENTS.md FR-4.18)."""
import json

import pytest

from addon_forge import cli, headless

HALF = '''test("one", function() expect(1).toBe(1) end)
local t = time()
test("two", function() expect(1).toBe(1) end)
'''
GOOD = 'test("fine", function() expect(time() > 0).toBe(true) end)\n'


@pytest.fixture
def addon(tmp_path):
    folder = tmp_path / "Trap"
    (folder / "tests").mkdir(parents=True)
    (folder / "Trap.toc").write_text("## Interface: 30300\n## Title: Trap\nCore.lua\n", encoding="utf-8")
    (folder / "Core.lua").write_text("local x = 1\n", encoding="utf-8")
    (folder / "tests" / "good.spec.lua").write_text(GOOD, encoding="utf-8")
    return folder


def _half(addon):
    (addon / "tests" / "half.spec.lua").write_text(HALF, encoding="utf-8")


def test_the_last_line_names_a_spec_file_that_did_not_load(addon, capsys):
    _half(addon)
    assert cli.main(["spec", str(addon)]) == 1
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last.startswith("FAILED: tests/half.spec.lua did not load")
    assert "4/4 spec tests passed" in last
    assert "good.spec.lua" not in last


def test_forge_test_says_that_a_file_did_not_load(addon, capsys):
    _half(addon)
    assert cli.main(["test", str(addon)]) == 1
    line = next(x for x in capsys.readouterr().out.splitlines() if "Offline specs" in x)
    assert "FAILED (4/4 tests in 2 file(s); 1 file(s) did not load)" in line


@pytest.mark.parametrize("source, name", [("local t = time()\n", "time"), ('local s = string.rep("a", 3)\n', "string"),
                                          ("MyGlobal = 1\n", "MyGlobal")])
def test_a_global_at_the_top_of_a_spec_file_gives_a_clear_error(addon, source, name):
    (addon / "tests" / "half.spec.lua").write_text("\n" + source, encoding="utf-8")
    result = headless.run_specs(addon, ["half"])
    errors = [e for run in result["runs"] for e in run["load_errors"]]
    assert len(errors) == 2
    for error in errors:
        first = error.splitlines()[0]
        assert first.startswith(f"spec: tests/half.spec.lua:2: '{name}' ")
        assert "before_load" in first and "test" in first
        assert "upvalue" not in error


def test_files_that_load_keep_the_summary_as_it_was(addon, capsys):
    assert cli.main(["spec", str(addon)]) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last.startswith("2/2 spec tests passed in 1 spec file(s).")
    assert headless.run_specs(addon)["not_loaded"] == []


def test_a_failing_test_is_no_load_failure(addon, capsys):
    (addon / "tests" / "bad.spec.lua").write_text('test("no", function() expect(1).toBe(2) end)\n', encoding="utf-8")
    assert cli.main(["spec", str(addon)]) == 1
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last.startswith("FAILED: 2/4 spec tests passed")
    assert "did not load" not in last


def test_a_syntax_error_and_a_dead_worker_count_as_not_loaded(addon):
    (addon / "tests" / "half.spec.lua").write_text("test(\n", encoding="utf-8")
    assert headless.run_specs(addon)["not_loaded"] == ["tests/half.spec.lua"]
    dead = headless._worker_died((addon, addon / "tests" / "good.spec.lua", "enUS"), RuntimeError("gone"))
    assert headless._not_loaded([dead]) == ["tests/good.spec.lua"]


def test_the_json_result_names_the_files_too(addon, capsys):
    _half(addon)
    assert cli.main(["spec", str(addon), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["not_loaded"] == ["tests/half.spec.lua"]
