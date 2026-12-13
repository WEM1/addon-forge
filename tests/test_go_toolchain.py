from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from addon_forge import agent_realm


def test_go_version_uses_module_and_auto_toolchain(tmp_path, monkeypatch):
    (tmp_path / "go.mod").write_text("module example\ngo 1.26.0\n")
    monkeypatch.setattr(agent_realm.shutil, "which", lambda command: "/go/bin/go")
    invoked = []
    def run(argv, **kwargs):
        invoked.append((argv, kwargs))
        return SimpleNamespace(returncode=0, stdout="go version go1.26.1 windows/amd64")
    monkeypatch.setattr(agent_realm.subprocess, "run", run)
    agent_realm._go_version(tmp_path)
    assert invoked[0][1]["cwd"] == tmp_path
    assert invoked[0][1]["env"]["GOTOOLCHAIN"] == "auto"
    assert invoked[0][1]["env"]["GOWORK"] == "off"


def test_go_environment_does_not_modify_parent_env(monkeypatch):
    monkeypatch.setenv("GOTOOLCHAIN", "local")
    result = agent_realm._go_environment()
    assert result["GOTOOLCHAIN"] == "auto"
    assert result["GOWORK"] == "off"


def _passing_realm(tmp_path, monkeypatch):
    """A realm on which every _preflight check passes except, possibly, the Go check."""
    (tmp_path / "e2e").mkdir()
    (tmp_path / "e2e" / "go.mod").write_text("module e2e\ngo 1.26.0\n")
    monkeypatch.setattr(agent_realm, "verify_azerothcore_checkout", lambda realm: True)
    monkeypatch.setattr(agent_realm, "check_tools", lambda: None)
    monkeypatch.setattr(agent_realm, "check_compose", lambda realm, **kwargs: None)
    monkeypatch.setattr(agent_realm, "_read_private_env",
                        lambda realm: (agent_realm.ENV_MARKER, {"DOCKER_DB_ROOT_PASSWORD": "a" * 64}, 3306))
    monkeypatch.setattr(agent_realm, "_compose_environment", lambda realm: {"AC_WARDEN_ENABLED": "0"})
    monkeypatch.setattr(agent_realm.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=0, stdout="ac-database\nac-authserver\nac-worldserver\n"))
    monkeypatch.setattr(agent_realm.shutil, "which", lambda command: None)   # no Go on this PC


def test_fixtures_in_the_go_container_need_no_go_on_the_pc(tmp_path, monkeypatch):
    # FR-10.21: with the docker runner the fixture's Go runs in the pinned image. Found live on
    # 2026-12-06 (runs 3e2b17168605, 2e418fddfab8): master_loot failed with "Go 1.21+ is required"
    # on a PC without Go, before the container started.
    _passing_realm(tmp_path, monkeypatch)
    assert agent_realm._preflight(tmp_path, runner="docker") == ("a" * 64, 3306)


def test_fixtures_on_the_host_still_need_go(tmp_path, monkeypatch):
    _passing_realm(tmp_path, monkeypatch)
    import pytest
    with pytest.raises(RuntimeError, match="Go 1.21"):
        agent_realm._preflight(tmp_path, runner="host")
