"""FR-4.16 (issue #167): spec runs go to parallel worker processes with the result of a serial run."""
import os
import shutil
from pathlib import Path

import pytest

from addon_forge import cli, headless, wowapi
from addon_forge.headless import run_specs

ROOT = Path(__file__).resolve().parents[1]
FIDELITY = ROOT / "tests" / "emulation" / "ClientFidelity"
SPECS = {
    "extra": 'test("an extra file passes", function() expect(2 + 2).toEqual(4) end)\n',
    "broken": 'test("a failing test stays failed", function() expect(1).toEqual(2) end)\n',
    "loops": 'test("a test that never ends", function() while true do end end)\n',
    "unknown": 'test("reads a global the emulator lacks", function() local x = ForgeMadeUpThing end)\n',
}


def _example(tmp_path, *names):
    addon = tmp_path / "ForgeExample"
    shutil.copytree(ROOT / "examples" / "ForgeExample", addon)
    for name in names:
        (addon / "tests" / f"{name}.spec.lua").write_text(SPECS[name], encoding="utf-8")
    return addon


def _die(job):
    """A worker that dies on one spec file (as a crashed process would)."""
    if job[1] is not None and job[1].name == "broken.spec.lua":
        os._exit(3)
    return headless._run_job(job)


def test_parallel_runs_give_the_serial_result_in_the_same_order(tmp_path):
    addon = tmp_path / "ClientFidelity"
    shutil.copytree(FIDELITY, addon)
    serial = run_specs(addon, jobs=1)
    parallel = run_specs(addon, jobs=4)
    assert parallel == serial
    assert [(r["spec"], r["locale"]) for r in parallel["runs"]][:2] == [(None, "enUS"), (None, "deDE")]


def test_a_failure_or_an_endless_spec_fails_only_its_own_file(tmp_path):
    addon = _example(tmp_path, "extra", "broken", "loops")
    result = run_specs(addon, jobs=4)
    status = {(Path(r["spec"]).name if r["spec"] else None): r["status"] for r in result["runs"]}
    assert result["status"] == "failed"
    assert status == {None: "passed", "layout.spec.lua": "passed", "extra.spec.lua": "passed",
                      "broken.spec.lua": "failed", "loops.spec.lua": "failed"}
    assert result == run_specs(addon, jobs=1)


def test_one_job_runs_in_forges_own_process(tmp_path, monkeypatch):
    addon = _example(tmp_path, "extra")
    monkeypatch.setattr("concurrent.futures.ProcessPoolExecutor",
                        lambda *a, **k: pytest.fail("a pool for one job"))
    assert run_specs(addon, jobs=1)["status"] == "passed"
    monkeypatch.setenv("FORGE_SPEC_JOBS", "1")
    assert run_specs(addon)["status"] == "passed"


def test_jobs_default_to_the_cpu_cores_and_never_exceed_them(monkeypatch):
    monkeypatch.delenv("FORGE_SPEC_JOBS", raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 6)
    assert headless.spec_jobs() == 6 and headless.spec_jobs(64) == 6 and headless.spec_jobs(2) == 2
    monkeypatch.setenv("FORGE_SPEC_JOBS", "3")
    assert headless.spec_jobs() == 3
    for bad in (0, -1):
        with pytest.raises(ValueError):
            headless.spec_jobs(bad)
    monkeypatch.setenv("FORGE_SPEC_JOBS", "many")
    with pytest.raises(ValueError):
        headless.spec_jobs()


def test_a_worker_that_dies_fails_its_runs_and_never_passes(tmp_path):
    addon = _example(tmp_path, "extra", "broken")
    jobs = headless._jobs(addon.resolve(), headless.spec_files(addon.resolve()))
    runs = headless._run_jobs(jobs, 2, fn=_die)
    by_spec = {}
    for run in runs:
        by_spec.setdefault(run["spec"] and Path(run["spec"]).name, []).append(run)
    assert all(run["status"] == "failed" for run in by_spec["broken.spec.lua"])
    assert any("worker" in " ".join(run["load_errors"]).lower() for run in by_spec["broken.spec.lua"])
    assert len(runs) == len(jobs) and [r["locale"] for r in runs] == [j[2] for j in jobs]


def test_workers_read_the_same_api_data_as_forge(tmp_path, monkeypatch):
    """The parent's client dump reaches the workers: a global missing from it is a warning there too
    (without the dump it would only be info, FR-4.5)."""
    dump = tmp_path / "globals-30300.txt"
    dump.write_text("CreateFrame\nUIParent\n", encoding="utf-8")
    monkeypatch.setattr(wowapi, "DUMP_PATH", dump)
    addon = _example(tmp_path, "unknown")
    serial, parallel = run_specs(addon, jobs=1), run_specs(addon, jobs=2)
    assert parallel == serial
    assert any(d["severity"] == "warning" and "ForgeMadeUpThing" in d["message"]
               for r in parallel["runs"] for d in r["diagnostics"])


def test_the_cli_takes_jobs(tmp_path, monkeypatch, capsys):
    addon = _example(tmp_path, "extra")
    assert cli.main(["spec", str(addon), "--jobs", "2"]) == 0
    assert cli.main(["test", str(addon), "--jobs", "2"]) == 0
    assert cli.main(["spec", str(addon), "--jobs", "0"]) != 0
