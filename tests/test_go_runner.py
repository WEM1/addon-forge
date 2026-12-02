"""FR-10.21: Go fixtures run in a pinned golang container on the worldserver's network."""
from pathlib import Path

import pytest

from addon_forge import go_runner

MODULE = Path("F:/forge/agent_scenarios")


def _env(folder):
    return {"PATH": "x", "E2E_AUTH_ADDR": "127.0.0.1:3724",
            "E2E_AUTH_DSN": "root:s3cret@tcp(127.0.0.1:13306)/acore_auth",
            "E2E_CHAR_DSN": "root:s3cret@tcp(127.0.0.1:13306)/acore_characters",
            "FORGE_LOOT_READY": str(folder / "ready.json"), "FORGE_LOOT_COMMANDS": str(folder),
            "FORGE_LANE": "2"}


def test_host_runner_is_plain_go(tmp_path):
    argv, env, name, cwd = go_runner.command(["test", "-run", "^X$"], _env(tmp_path), module=MODULE,
                                             folder=tmp_path, runner="host")
    assert argv == ["go", "test", "-run", "^X$"] and cwd == MODULE and name is None
    assert env["E2E_AUTH_ADDR"] == "127.0.0.1:3724"


def test_docker_runner_uses_the_pinned_image_on_the_worldserver_network(tmp_path):
    argv, env, name, cwd = go_runner.command(["test", "-run", "^X$"], _env(tmp_path), module=MODULE,
                                             folder=tmp_path, runner="docker")
    assert argv[:3] == ["docker", "run", "--rm"] and cwd is None
    assert argv[argv.index("--name") + 1] == name and name.startswith("forge-fixture-")
    assert argv[argv.index("--network") + 1] == "container:ac-worldserver"
    assert "-p" not in argv and "--publish" not in argv
    image = argv.index(go_runner.GO_IMAGE)
    assert go_runner.GO_IMAGE.startswith("golang@sha256:") and argv[image + 1:] == ["go", "test", "-run", "^X$"]
    mounts = [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]
    assert f"{MODULE.as_posix()}:/src:ro" in mounts
    assert f"{tmp_path.as_posix()}:/forge" in mounts
    assert {"forge-go-mod:/go/pkg/mod", "forge-go-build:/root/.cache/go-build"} <= set(mounts)
    assert argv[argv.index("-w") + 1] == "/src"
    # Values never on the command line: only names, the values travel in the child's environment.
    assert not any("s3cret" in a for a in argv)
    named = [argv[i + 1] for i, a in enumerate(argv) if a == "-e"]
    assert all("=" not in n for n in named) and "E2E_AUTH_DSN" in named and "PATH" not in named
    assert env["E2E_AUTH_ADDR"] == "ac-authserver:3724"
    assert env["E2E_AUTH_DSN"] == "root:s3cret@tcp(ac-database:3306)/acore_auth"
    assert env["FORGE_LOOT_READY"] == "/forge/ready.json" and env["FORGE_LOOT_COMMANDS"] == "/forge"
    assert env["FORGE_LANE"] == "2" and env["GOTOOLCHAIN"] == "local"


def test_a_path_outside_the_run_folder_is_refused(tmp_path):
    env = {**_env(tmp_path), "FORGE_MEMBER_RESULT": str(tmp_path.parent / "elsewhere.json")}
    with pytest.raises(ValueError, match="FORGE_MEMBER_RESULT"):
        go_runner.command(["test"], env, module=MODULE, folder=tmp_path, runner="docker")
    with pytest.raises(ValueError, match="runner"):
        go_runner.command(["test"], _env(tmp_path), module=MODULE, folder=tmp_path, runner="podman")


def test_remove_deletes_only_its_own_container():
    ran = []
    go_runner.remove("forge-fixture-0123abcd", run=lambda argv, **_: ran.append(argv))
    assert ran == [["docker", "rm", "-f", "forge-fixture-0123abcd"]]
    go_runner.remove(None, run=lambda argv, **_: pytest.fail("nothing to remove"))
    with pytest.raises(ValueError):
        go_runner.remove("ac-worldserver", run=lambda argv, **_: None)


def test_the_runner_is_read_from_the_realm_section(tmp_path):
    from addon_forge.config import load_config
    toml = tmp_path / "forge.toml"
    toml.write_text('[client]\nwow_dir = "w"\n')
    assert load_config(toml).fixtures == "docker"
    toml.write_text('[client]\nwow_dir = "w"\n[realm]\nfixtures = "host"\n')
    assert load_config(toml).fixtures == "host"
    toml.write_text('[client]\nwow_dir = "w"\n[realm]\nfixtures = "vm"\n')
    with pytest.raises(ValueError, match="fixtures"):
        load_config(toml)
