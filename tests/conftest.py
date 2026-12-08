"""Keep tests independent of a developer's local client dump, Codex data and decompilation."""
import pytest

from addon_forge import wowapi


@pytest.fixture(autouse=True)
def isolate_client_dump(monkeypatch, tmp_path_factory):
    monkeypatch.setattr(wowapi, "DUMP_PATH", tmp_path_factory.mktemp("api") / "globals-30300.txt")
    monkeypatch.setattr(wowapi, "CODEX_DIR", tmp_path_factory.mktemp("codex"))
    monkeypatch.setattr(wowapi, "DECOMP_DIR", tmp_path_factory.mktemp("decomp") / "absent")


@pytest.fixture(autouse=True)
def serial_specs(monkeypatch):
    """FR-4.16: tests replace wowapi functions, which worker processes would not see; spec runs stay in
    the test's own process unless a test asks for workers (tests/test_parallel_specs.py)."""
    monkeypatch.setenv("FORGE_SPEC_JOBS", "1")
