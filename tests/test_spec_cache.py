"""FR-16.16: a live session's offline gate reuses a passing spec run only for identical inputs."""
import shutil
from pathlib import Path

from addon_forge import spec_cache

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "ForgeExample"


def _setup(tmp_path):
    addon = tmp_path / "ForgeExample"
    shutil.copytree(EXAMPLE, addon)
    forge = tmp_path / "forge-src"
    (forge / "headless").mkdir(parents=True)
    (forge / "headless" / "wow.lua").write_text("-- emulator\n")
    api = tmp_path / "api"
    api.mkdir()
    (api / "globals-30300.txt").write_text("CreateFrame\n")
    decomp = tmp_path / "decomp"
    decomp.mkdir()
    (decomp / "Events.h").write_text("EVENT\n")
    return addon, (forge, api), decomp


def _runner(status="passed"):
    calls = []

    def run(addon):
        calls.append(addon)
        return {"status": status, "specs": 1, "tests": 2, "passed": 2 if status == "passed" else 1, "failures": []}
    return calls, run


def test_a_passing_run_is_reused_only_for_identical_inputs(tmp_path):
    addon, roots, decomp = _setup(tmp_path)
    calls, run = _runner()
    gate = lambda: spec_cache.offline_gate(addon, run=run, roots=roots, listed=(decomp,))  # noqa: E731
    first = gate()
    assert first["status"] == "passed" and not first.get("cached") and len(calls) == 1
    again = gate()
    assert again["status"] == "passed" and again["cached"] is True and len(calls) == 1
    assert (addon.parent / ".forge-runs" / "spec-cache" / "ForgeExample.json").is_file()
    # Evidence beside the addon never counts; every input does.
    (addon / ".forge-runs").mkdir(exist_ok=True)
    (addon / ".forge-runs" / "x.png").write_bytes(b"png")
    assert gate()["cached"] is True
    changes = [
        lambda: (addon / "ForgeExample.lua").write_text((addon / "ForgeExample.lua").read_text() + "\n-- edit\n"),
        lambda: next((addon / "tests").glob("*.spec.lua")).write_text("test('x', function() end)\n"),
        lambda: (roots[0] / "headless" / "wow.lua").write_text("-- emulator v2\n"),
        lambda: (roots[1] / "globals-30300.txt").write_text("CreateFrame\nGetTime\n"),
        lambda: (decomp / "More.h").write_text("more\n"),
    ]
    for number, change in enumerate(changes, 2):
        change()
        result = gate()
        assert not result.get("cached") and len(calls) == number, f"change {number} must re-run the specs"
        assert gate()["cached"] is True


def test_a_failed_run_is_never_reused(tmp_path):
    addon, roots, decomp = _setup(tmp_path)
    calls, run = _runner("failed")
    for expected in (1, 2):
        result = spec_cache.offline_gate(addon, run=run, roots=roots, listed=(decomp,))
        assert result["status"] == "failed" and not result.get("cached") and len(calls) == expected


def test_a_tampered_or_broken_record_is_ignored(tmp_path):
    addon, roots, decomp = _setup(tmp_path)
    calls, run = _runner()
    spec_cache.offline_gate(addon, run=run, roots=roots, listed=(decomp,))
    record = addon.parent / ".forge-runs" / "spec-cache" / "ForgeExample.json"
    record.write_text("{not json")
    assert not spec_cache.offline_gate(addon, run=run, roots=roots, listed=(decomp,)).get("cached")
    record.write_text('{"fingerprint": "abc", "result": {"status": "passed"}}')
    assert not spec_cache.offline_gate(addon, run=run, roots=roots, listed=(decomp,)).get("cached")
    assert len(calls) == 3
