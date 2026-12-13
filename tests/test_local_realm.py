"""Safety-first tests of local AzerothCore bootstrap (no daemon/game needed)."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from addon_forge import local_realm as realm
from addon_forge import db_guard

ORIGINAL_BLOCK = db_guard.block_unknown_database_volume


@pytest.fixture(autouse=True)
def stub_new_database_volume_inspection(monkeypatch):
    # Existing local realm unit tests exercise config creation without Docker;
    # db_guard is tested separately below.
    monkeypatch.setattr(db_guard, "block_unknown_database_volume", lambda root: None)


def fixture_paths(tmp_path):
    original = tmp_path / "RisingGods"
    original.mkdir()
    (original / "Wow.exe").write_bytes(b"game")
    (original / "Data" / "deDE").mkdir(parents=True)
    (original / "Data" / "deDE" / "realmlist.wtf").write_text(
        "set realmlist rising-gods.example\n", encoding="utf-8"
    )
    (original / "WTF").mkdir()
    (original / "WTF" / "credentials.wtf").write_text("private")
    return original, tmp_path / "ForgeTest", tmp_path / "azerothcore"


def test_plan_does_not_touch_local_files_or_docker(tmp_path, monkeypatch):
    source, target, checkout = fixture_paths(tmp_path)
    monkeypatch.setattr(realm, "check_tools", lambda: pytest.fail("unexpected Docker"))
    realm.setup(source, target, checkout, "deDE", tmp_path / "forge.local.toml")
    assert not target.exists() and not checkout.exists()
    assert "rising-gods.example" in (source / "Data" / "deDE" / "realmlist.wtf").read_text()


def test_copies_isolated_client_without_rising_gods_wtf(tmp_path):
    source, target, _ = fixture_paths(tmp_path)
    realm.make_test_copy(source, target)
    assert (target / "Wow.exe").exists()
    assert not (target / "WTF").exists()
    assert json.loads((target / realm.MARKER).read_text())["source"] == str(source)
    # Never modify the original game.
    assert (source / "WTF" / "credentials.wtf").read_text() == "private"


def test_existing_nonforge_folder_not_overwritten(tmp_path):
    source, target, _ = fixture_paths(tmp_path)
    target.mkdir()
    (target / "anything").write_text("untouched")
    with pytest.raises(RuntimeError, match="unmarked"):
        realm.make_test_copy(source, target)
    assert (target / "anything").read_text() == "untouched"


def test_overlapping_paths_rejected(tmp_path):
    source, _, realm_path = fixture_paths(tmp_path)
    with pytest.raises(ValueError, match="separate"):
        realm.paths(source, source / "test", realm_path)


def test_local_env_private_and_loopback_only(tmp_path):
    root = tmp_path / "ac"
    root.mkdir()
    realm.ensure_local_env(root)
    contents = (root / ".env").read_text()
    assert "DOCKER_DB_ROOT_PASSWORD=" in contents
    for name, port in realm.LOCAL_PORTS.items():
        assert f"{name}=127.0.0.1:{port}" in contents
    realm.ensure_local_env(root)
    assert (root / ".env").read_text() == contents


def test_existing_insecure_env_rejected_not_overwritten(tmp_path):
    root = tmp_path / "ac"
    root.mkdir()
    env = root / ".env"
    env.write_text("DOCKER_DB_ROOT_PASSWORD=abc\nDOCKER_WORLD_EXTERNAL_PORT=0.0.0.0:8085\n")
    with pytest.raises(RuntimeError):
        realm.ensure_local_env(root)
    assert "0.0.0.0" in env.read_text()


def test_compose_rejects_exposed_public_bindings(tmp_path, monkeypatch):
    root = tmp_path / "ac"
    root.mkdir()
    realm.ensure_local_env(root)
    services = {}
    for name, port in realm.EXPECTED_PORTS:
        services.setdefault(name, {"ports": []})["ports"].append({
            "target": port, "published": str(port), "host_ip": "127.0.0.1"
        })
    services["ac-database"]["environment"] = {
        "MYSQL_ROOT_PASSWORD": (root / ".env").read_text().split("DOCKER_DB_ROOT_PASSWORD=")[1].splitlines()[0]
    }
    monkeypatch.setattr(realm, "_run", lambda *a, **kw:
                        SimpleNamespace(stdout=json.dumps({"services": services})))
    realm.check_compose(root)
    services["ac-worldserver"]["ports"][0]["host_ip"] = "0.0.0.0"
    with pytest.raises(RuntimeError, match="Unsafe Docker host binding"):
        realm.check_compose(root)


def test_config_file_refuses_existing_other_client(tmp_path):
    _, target, checkout = fixture_paths(tmp_path)
    path = tmp_path / "forge.local.toml"
    path.write_text('[client]\nwow_dir="C:/SomeoneElse"\n[realm]\nsource_dir="C:/wrong"\n')
    with pytest.raises(RuntimeError, match="won't overwrite"):
        realm.local_config_file(path, target, checkout)
    assert "SomeoneElse" in path.read_text()


def test_symlinks_refused_before_copy(tmp_path):
    source, target, _ = fixture_paths(tmp_path)
    outside = tmp_path / "other"
    outside.mkdir()
    try:
        (source / "linked").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="link"):
        realm.make_test_copy(source, target)
    assert not target.exists()

def test_adopt_existing_copy_preserves_original_and_moves_only_test_wtf(tmp_path):
    source, target, _ = fixture_paths(tmp_path)
    target.mkdir()
    (target / "Wow.exe").write_bytes(b"copied-game")
    (target / "WTF").mkdir()
    (target / "WTF" / "Config.wtf").write_text("Rising Gods configuration")
    realm.adopt_existing_test_copy(source, target)
    assert (target / realm.MARKER).is_file()
    assert not (target / "WTF").exists()
    assert (target / ".forge-original-WTF-backup" / "Config.wtf").read_text() == "Rising Gods configuration"
    assert (source / "WTF" / "credentials.wtf").read_text() == "private"
    realm.adopt_existing_test_copy(source, target)


def test_adoption_refuses_wtf_backup_collision(tmp_path):
    source, target, _ = fixture_paths(tmp_path)
    target.mkdir()
    (target / "Wow.exe").touch()
    (target / "WTF").mkdir()
    (target / ".forge-original-WTF-backup").mkdir()
    with pytest.raises(RuntimeError, match="both WTF"):
        realm.adopt_existing_test_copy(source, target)
    assert not (target / realm.MARKER).exists()


def test_existing_copy_requires_explicit_adoption(tmp_path, monkeypatch):
    source, target, checkout = fixture_paths(tmp_path)
    target.mkdir()
    (target / "Wow.exe").touch()
    monkeypatch.setattr(realm, "check_tools", lambda: None)
    with pytest.raises(RuntimeError, match="--adopt-existing-test-wow"):
        realm.setup(source, target, checkout, "deDE",
                    tmp_path / "forge.local.toml", approve=True)
    assert not checkout.exists()

def test_existing_test_copy_no_source_plan_is_read_only(tmp_path, monkeypatch):
    _, target, checkout = fixture_paths(tmp_path)
    target.mkdir()
    (target / "Wow.exe").touch()
    monkeypatch.setattr(realm, "check_tools", lambda: pytest.fail("No Docker in plan"))
    realm.setup(None, target, checkout, "deDE",
                tmp_path / "forge.local.toml", adopt_existing=True)
    assert not (target / realm.MARKER).exists()
    assert not checkout.exists()


def test_missing_test_client_requires_original_source(tmp_path):
    with pytest.raises(ValueError, match="--source-wow"):
        realm.paths(None, tmp_path / "nonexistent-client", tmp_path / "azerothcore")


def test_existing_test_copy_without_source_is_adoptable(tmp_path):
    _, target, checkout = fixture_paths(tmp_path)
    target.mkdir()
    (target / "Wow.exe").touch()
    (target / "WTF").mkdir()
    (target / "WTF" / "Config.wtf").write_text("old account settings")
    source, test, selected_realm = realm.paths(None, target, checkout)
    assert source is None and test == target and selected_realm == checkout
    realm.adopt_existing_test_copy(None, target)
    assert (target / realm.MARKER).exists()
    assert not (target / "WTF").exists()
    assert (target / ".forge-original-WTF-backup" / "Config.wtf").read_text() == "old account settings"
    assert realm.verify_test_copy(target, None)


def test_no_source_requires_explicit_adoption_before_any_clone(tmp_path, monkeypatch):
    _, target, checkout = fixture_paths(tmp_path)
    target.mkdir()
    (target / "Wow.exe").touch()
    monkeypatch.setattr(realm, "check_tools", lambda: None)
    with pytest.raises(RuntimeError, match="--adopt-existing-test-wow"):
        realm.setup(None, target, checkout, "deDE",
                    tmp_path / "forge.local.toml", approve=True)
    assert not checkout.exists()

def test_existing_db_port_can_change_only_with_approval(tmp_path):
    root = tmp_path / "ac"
    root.mkdir()
    realm.ensure_local_env(root)
    before = (root / ".env").read_text()
    with pytest.raises(ValueError, match="approve-port-change"):
        realm.ensure_local_env(root, db_port=13306)
    assert (root / ".env").read_text() == before
    realm.ensure_local_env(root, db_port=13306, approve_port_change=True)
    after = (root / ".env").read_text()
    assert "DOCKER_DB_EXTERNAL_PORT=127.0.0.1:13306" in after
    assert before.split("DOCKER_DB_ROOT_PASSWORD=")[1].splitlines()[0] == after.split("DOCKER_DB_ROOT_PASSWORD=")[1].splitlines()[0]


def test_existing_custom_env_not_overwritten(tmp_path):
    root = tmp_path / "ac"
    root.mkdir()
    realm.ensure_local_env(root)
    path = root / ".env"
    content = path.read_text().replace("# Local Addon Forge realm only. Keep private.", "# user-managed")
    path.write_text(content)
    with pytest.raises(RuntimeError, match="not created by Addon Forge"):
        realm.ensure_local_env(root, db_port=13306, approve_port_change=True)
    assert path.read_text() == content


def test_resolved_compose_accepts_alternate_local_db_host_port(tmp_path, monkeypatch):
    root = tmp_path / "ac"
    root.mkdir()
    realm.ensure_local_env(root, db_port=13306, approve_port_change=True)
    services = {}
    for name, port in realm.EXPECTED_PORTS:
        services.setdefault(name, {"ports": []})["ports"].append({
            "target": port, "published": str(13306 if name == "ac-database" else port),
            "host_ip": "127.0.0.1"
        })
    password = (root / ".env").read_text().split("DOCKER_DB_ROOT_PASSWORD=")[1].splitlines()[0]
    services["ac-database"]["environment"] = {"MYSQL_ROOT_PASSWORD": password}
    monkeypatch.setattr(realm, "_run", lambda *a, **kw:
                        SimpleNamespace(stdout=json.dumps({"services": services})))
    realm.check_compose(root)


def _safe_compose(tmp_path, monkeypatch):
    root = tmp_path / "ac"
    root.mkdir()
    realm.ensure_local_env(root)
    services = {}
    for name, port in realm.EXPECTED_PORTS:
        services.setdefault(name, {"ports": []})["ports"].append({
            "target": port, "published": str(port), "host_ip": "127.0.0.1"
        })
    password = (root / ".env").read_text().split("DOCKER_DB_ROOT_PASSWORD=")[1].splitlines()[0]
    services["ac-database"]["environment"] = {"MYSQL_ROOT_PASSWORD": password}
    monkeypatch.setattr(realm, "_run", lambda *a, **kw:
                        SimpleNamespace(stdout=json.dumps({"services": services})))
    return root


def test_the_fixture_preflight_writes_nothing_to_stdout(tmp_path, monkeypatch, capsys):
    # FR-6.18: found live 2026-12-13, `agent session --approve-fixtures` printed the compose
    # check lines before the JSON result, so stdout was no longer parseable.
    from addon_forge import agent_realm
    root = _safe_compose(tmp_path, monkeypatch)
    (root / "e2e").mkdir()
    (root / "e2e" / "go.mod").write_text("module e2e\ngo 1.26.0\n")
    monkeypatch.setattr(agent_realm, "verify_azerothcore_checkout", lambda path: True)
    monkeypatch.setattr(agent_realm, "check_tools", lambda: None)
    monkeypatch.setattr(agent_realm, "_compose_environment", lambda path: {"AC_WARDEN_ENABLED": "0"})
    monkeypatch.setattr(agent_realm.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=0, stdout="ac-database\nac-authserver\nac-worldserver\n"))
    capsys.readouterr()
    agent_realm._preflight(root, runner="docker")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Verified Docker Compose binds" in captured.err


def test_local_realm_commands_still_print_the_compose_check(tmp_path, monkeypatch, capsys):
    root = _safe_compose(tmp_path, monkeypatch)
    capsys.readouterr()
    realm.check_compose(root)
    assert "Verified Docker Compose binds" in capsys.readouterr().out


def test_resume_uses_no_build_and_preserves_volumes(tmp_path, monkeypatch):
    root = tmp_path / "ac"
    root.mkdir()
    realm.ensure_local_env(root)
    calls = []
    monkeypatch.setattr(realm, "verify_azerothcore_checkout", lambda path: True)
    monkeypatch.setattr(realm, "check_tools", lambda: None)
    monkeypatch.setattr(realm, "check_compose", lambda path: None)
    monkeypatch.setattr(realm, "_run", lambda command, **kw: calls.append(command))
    monkeypatch.setattr(db_guard, "verify_database_healthy", lambda path: None)
    realm.start_existing(root, db_port=13306, approve_port_change=True)
    assert ["docker", "compose", "up", "-d", "--no-build"] in calls
    assert not any("--build" in cmd for cmd in calls)

def test_unknown_database_volume_blocks_password_creation(tmp_path, monkeypatch):
    root = tmp_path / "ac"
    root.mkdir()
    config = {"services": {"ac-database": {"volumes": [
        {"type": "volume", "source": "ac-database", "target": "/var/lib/mysql"}]}},
        "volumes": {"ac-database": {"name": "existing-db"}}}
    def docker(argv, **kwargs):
        if argv[1:3] == ["compose", "config"]:
            return SimpleNamespace(returncode=0, stdout=json.dumps(config))
        if argv[1:3] == ["volume", "inspect"]:
            return SimpleNamespace(returncode=0, stdout='[{}]')
        pytest.fail(f"Unexpected Docker call: {argv}")
    monkeypatch.setattr(db_guard, "_capture", docker)
    with pytest.raises(RuntimeError, match="Existing MySQL volume"):
        ORIGINAL_BLOCK(root)
    assert not (root / ".env").exists()


def test_new_database_volume_allows_password_creation(tmp_path, monkeypatch):
    root = tmp_path / "ac"
    root.mkdir()
    config = {"services": {"ac-database": {"volumes": [
        {"type": "volume", "source": "ac-database", "target": "/var/lib/mysql"}]}},
        "volumes": {"ac-database": {"name": "fresh-db"}}}
    def docker(argv, **kwargs):
        if argv[1:3] == ["compose", "config"]:
            return SimpleNamespace(returncode=0, stdout=json.dumps(config))
        if argv[1:3] == ["volume", "inspect"]:
            return SimpleNamespace(returncode=1, stdout="")
        if argv[1:3] == ["volume", "ls"]:
            return SimpleNamespace(returncode=0, stdout="")
        pytest.fail(f"Unexpected Docker call: {argv}")
    monkeypatch.setattr(db_guard, "_capture", docker)
    db_guard.block_unknown_database_volume(root)


def test_db_health_authentication_mismatch_fails_without_passwords(tmp_path, monkeypatch):
    outputs = iter([
        {"Status": "starting", "Log": []},
        {"Status": "unhealthy", "Log": [{
            "ExitCode": 1,
            "Output": "ERROR 1045 (28000): Access denied for user 'root'@'localhost'"}]}
    ])
    def docker(argv, **kwargs):
        if argv[1:3] == ["compose", "up"]:
            return SimpleNamespace(returncode=0, stdout="")
        if argv[1] == "inspect":
            return SimpleNamespace(returncode=0, stdout=json.dumps(next(outputs)))
        pytest.fail(f"Unexpected Docker call: {argv}")
    monkeypatch.setattr(db_guard, "_capture", docker)
    monkeypatch.setattr(db_guard.time, "sleep", lambda seconds: None)
    with pytest.raises(RuntimeError, match="ERROR 1045"):
        db_guard.verify_database_healthy(tmp_path, attempts=2)


def test_db_health_success(tmp_path, monkeypatch):
    calls = []
    def docker(argv, **kwargs):
        calls.append(argv)
        if argv[1] == "inspect":
            return SimpleNamespace(returncode=0, stdout=json.dumps({"Status": "healthy", "Log": []}))
        return SimpleNamespace(returncode=0, stdout="")
    monkeypatch.setattr(db_guard, "_capture", docker)
    db_guard.verify_database_healthy(tmp_path, attempts=1)
    assert ["docker", "compose", "up", "-d", "--no-deps", "ac-database"] in calls


def _compose_services(root, *, soap=False):
    services = {}
    for name, port in realm.EXPECTED_PORTS | ({("ac-worldserver", realm.SOAP_PORT)} if soap else set()):
        services.setdefault(name, {"ports": []})["ports"].append({
            "target": port, "published": str(port), "host_ip": "127.0.0.1"
        })
    services["ac-database"]["environment"] = {
        "MYSQL_ROOT_PASSWORD": (root / ".env").read_text().split("DOCKER_DB_ROOT_PASSWORD=")[1].splitlines()[0]
    }
    return services


def test_compose_refuses_a_published_soap_port_even_on_loopback(tmp_path, monkeypatch):
    """SECURITY.md SC-024: no SOAP console, not even on 127.0.0.1."""
    root = tmp_path / "ac"
    root.mkdir()
    realm.ensure_local_env(root)
    services = _compose_services(root, soap=True)
    monkeypatch.setattr(realm, "_run", lambda *a, **kw:
                        SimpleNamespace(stdout=json.dumps({"services": services})))
    with pytest.raises(RuntimeError, match="SOAP port 7878.*--approve-local-setup"):
        realm.check_compose(root)
    assert "DOCKER_SOAP_EXTERNAL_PORT=127.0.0.1:7878" in (root / ".env").read_text(), \
        "the .env keeps SOAP on loopback in case the override is lost"


HAND_MADE_OVERRIDE = (
    "﻿services:\n"
    "  ac-worldserver:\n"
    "    environment:\n"
    "      AC_ALE_ENABLED: \"1\"\n"
    "    volumes:\n"
    "      - ./env/dist/lua_scripts:/azerothcore/env/dist/lua_scripts\n"
)


def test_soap_override_keeps_the_users_own_settings(tmp_path):
    root = tmp_path / "ac"
    root.mkdir()
    path = root / realm.OVERRIDE
    path.write_text(HAND_MADE_OVERRIDE, encoding="utf-8", newline="")
    assert realm.soap_override_needed(root)
    realm.close_soap_port(root)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("﻿services:\n  ac-worldserver:\n    # Addon Forge: no SOAP port")
    assert "    ports: !override\n      - ${DOCKER_WORLD_EXTERNAL_PORT:-8085}:8085\n" in text
    assert "7878" not in text
    for line in HAND_MADE_OVERRIDE.lstrip("﻿").splitlines():
        assert line in text, "every hand-made line stays"
    realm.close_soap_port(root)
    assert path.read_text(encoding="utf-8") == text, "applying it twice changes nothing"
    assert not realm.soap_override_needed(root)


def test_soap_override_is_created_or_refused_never_guessed(tmp_path):
    root = tmp_path / "ac"
    root.mkdir()
    realm.close_soap_port(root)
    assert (root / realm.OVERRIDE).read_text(encoding="utf-8").startswith(
        "services:\n  ac-worldserver:\n    # Addon Forge")
    for body in ("services:\n  ac-worldserver:\n    ports:\n      - 1:1\n",
                 "version: '3'\n"):
        other = tmp_path / f"case{len(body)}"
        other.mkdir()
        (other / realm.OVERRIDE).write_text(body, encoding="utf-8")
        with pytest.raises(RuntimeError, match="by hand"):
            realm.close_soap_port(other)
        assert (other / realm.OVERRIDE).read_text(encoding="utf-8") == body
    crlf = tmp_path / "crlf"
    crlf.mkdir()
    (crlf / realm.OVERRIDE).write_bytes(b"services:\r\n  ac-database:\r\n    image: x\r\n")
    realm.close_soap_port(crlf)
    data = (crlf / realm.OVERRIDE).read_bytes()
    assert b"\r\n  ac-worldserver:\r\n    # Addon Forge" in data and b"\n\n" not in data.replace(b"\r\n", b"")


def test_start_adds_the_override_only_with_approval(tmp_path, monkeypatch):
    root = tmp_path / "ac"
    root.mkdir()
    realm.ensure_local_env(root)
    monkeypatch.setattr(realm, "verify_azerothcore_checkout", lambda r: True)
    monkeypatch.setattr(realm, "check_tools", lambda: None)
    monkeypatch.setattr(realm, "check_compose", lambda r: (_ for _ in ()).throw(RuntimeError("stop")))
    with pytest.raises(RuntimeError, match="stop"):
        realm.start_existing(root)
    assert not (root / realm.OVERRIDE).exists(), "no change without --approve-local-setup"
    with pytest.raises(RuntimeError, match="stop"):
        realm.start_existing(root, approve=True)
    assert not realm.soap_override_needed(root)


def test_realmlist_backup_and_idempotence(tmp_path):
    root = tmp_path / "WoW"
    (root / "Data" / "enUS").mkdir(parents=True)
    (root / "Wow.exe").write_bytes(b"game")
    target = root / "Data" / "enUS" / "realmlist.wtf"
    original = b"set realmlist localhost\r\nset patchlist localhost\r\n"
    target.write_bytes(original)
    result, backup = realm.configure_realmlist(root, locale="enUS")
    assert result == target
    assert backup.read_bytes() == original
    assert "set realmlist 127.0.0.1" in target.read_text()
    result2, backup2 = realm.configure_realmlist(root, locale="enUS")
    assert result2 == target and backup2 == backup


def test_realmlist_never_overwrites_existing_backup(tmp_path):
    root = tmp_path / "WoW"
    (root / "Data" / "enUS").mkdir(parents=True)
    (root / "Wow.exe").touch()
    target = root / "Data" / "enUS" / "realmlist.wtf"
    target.write_text("set realmlist other.example")
    backup = target.with_name("realmlist.wtf.forge-backup")
    backup.write_text("untouched")
    with pytest.raises(RuntimeError):
        realm.configure_realmlist(root, locale="enUS")
    assert backup.read_text() == "untouched"
    assert target.read_text() == "set realmlist other.example"


# --- NFR-1.12 / SC-023: the realm is built from pinned versions ---------------------------------

UPSTREAM_DOCKERFILE = (
    "ARG CMAKE_EXTRA_OPTIONS=\"\"\n"
    "RUN cmake /azerothcore \\\n"
    "       -DBoost_USE_STATIC_LIBS=\"ON\"                    \\\n"
    "    && cmake --build .\n"
)


def _fake_git(heads):
    """A git stand-in: records commands, answers rev-parse and remote get-url from `heads`."""
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        if argv[:2] == ["git", "init"]:
            Path(argv[2]).mkdir(parents=True)
        if argv[0] == "git" and argv[-2:] == ["--detach", "FETCH_HEAD"]:
            where = Path(argv[2])
            heads[where] = heads.pop(("fetched", where))
            if where.name != "mod-ale":
                (where / "docker-compose.yml").write_text("services: {}\n")
                (where / "apps" / "docker").mkdir(parents=True)
                (where / "apps" / "docker" / "Dockerfile").write_text(UPSTREAM_DOCKERFILE)
        if argv[0] == "git" and "fetch" in argv:
            heads[("fetched", Path(argv[2]))] = argv[-1]
        if argv[-2:] == ["rev-parse", "HEAD"]:
            return SimpleNamespace(stdout=heads[Path(argv[2])] + "\n")
        if argv[-3:] == ["remote", "get-url", "origin"]:
            url = realm.MOD_ALE_REPO if Path(argv[2]).name == "mod-ale" else realm.OFFICIAL_REPO
            return SimpleNamespace(stdout=url + "\n")
        return SimpleNamespace(stdout="")
    return calls, run


def test_setup_clones_both_repositories_at_their_pins(tmp_path, monkeypatch):
    root = tmp_path / "ac"
    calls, run = _fake_git({})
    monkeypatch.setattr(realm, "_run", run)
    realm.clone_azerothcore(root)
    realm.install_mod_ale(root)
    assert ["git", "-C", str(root), "fetch", "--depth", "1", "origin", realm.AZEROTHCORE_COMMIT] in calls
    ale = root / "modules" / "mod-ale"
    assert ["git", "-C", str(ale), "fetch", "--depth", "1", "origin", realm.MOD_ALE_COMMIT] in calls
    assert not any("clone" in argv for argv in calls), "no clone of a moving branch"
    assert len(realm.AZEROTHCORE_COMMIT) == 40 and len(realm.MOD_ALE_COMMIT) == 40
    dockerfile = (root / "apps" / "docker" / "Dockerfile").read_text()
    assert "$CMAKE_EXTRA_OPTIONS" in dockerfile.split('-DBoost_USE_STATIC_LIBS="ON"')[1].split("&&")[0], \
        "the build argument reaches cmake"
    realm.install_mod_ale(root)
    assert (root / "apps" / "docker" / "Dockerfile").read_text() == dockerfile, "patching twice changes nothing"
    assert (root / "env" / "dist" / "lua_scripts").is_dir()


def test_a_checkout_at_another_commit_is_refused_not_moved(tmp_path, monkeypatch):
    root = tmp_path / "ac"
    (root / "modules" / "mod-ale").mkdir(parents=True)
    (root / "docker-compose.yml").write_text("services: {}\n")
    heads = {root: "1" * 40, root / "modules" / "mod-ale": realm.MOD_ALE_COMMIT}
    calls, run = _fake_git(heads)
    monkeypatch.setattr(realm, "_run", run)
    with pytest.raises(RuntimeError, match=f"pins {realm.AZEROTHCORE_COMMIT}"):
        realm.clone_azerothcore(root)
    heads[root] = realm.AZEROTHCORE_COMMIT
    realm.clone_azerothcore(root)
    heads[root / "modules" / "mod-ale"] = "2" * 40
    with pytest.raises(RuntimeError, match=f"pins {realm.MOD_ALE_COMMIT}"):
        realm.install_mod_ale(root)
    assert not any("checkout" in argv or "fetch" in argv for argv in calls), "never moves the user's checkout"
    (root / "apps" / "docker").mkdir(parents=True)
    (root / "apps" / "docker" / "Dockerfile").write_text("FROM x\n")
    heads[root / "modules" / "mod-ale"] = realm.MOD_ALE_COMMIT
    with pytest.raises(RuntimeError, match="by hand"):
        realm.install_mod_ale(root)


def test_pin_override_adds_database_digest_lua51_and_ale(tmp_path):
    root = tmp_path / "ac"
    root.mkdir()
    realm.pin_realm(root)
    text = (root / realm.OVERRIDE).read_text(encoding="utf-8")
    assert f"    image: {realm.DATABASE_IMAGE}\n" in text and "@sha256:" in realm.DATABASE_IMAGE
    assert '        CMAKE_EXTRA_OPTIONS: "-DLUA_VERSION=lua51"\n' in text
    assert '      AC_ALE_ENABLED: "1"\n' in text
    assert "      - ./env/dist/lua_scripts:/azerothcore/env/dist/lua_scripts\n" in text
    assert "7878" not in text and "# Addon Forge: no SOAP port" in text
    realm.pin_realm(root)
    assert (root / realm.OVERRIDE).read_text(encoding="utf-8") == text, "applying it twice changes nothing"
    assert not realm.pin_override_needed(root)
    # The owner's hand-made realm: SOAP closed and mod-ale on, but no digest and no Lua 5.1 argument.
    own = tmp_path / "own"
    own.mkdir()
    (own / realm.OVERRIDE).write_text(
        "services:\n  ac-worldserver:\n    # Addon Forge: no SOAP port (SECURITY.md SC-024)\n"
        "    ports: !override\n      - ${DOCKER_WORLD_EXTERNAL_PORT:-8085}:8085\n"
        "    environment:\n      AC_WARDEN_ENABLED: \"0\"\n      AC_ALE_ENABLED: \"1\"\n"
        "    volumes:\n      - ./env/dist/lua_scripts:/azerothcore/env/dist/lua_scripts\n", encoding="utf-8")
    assert realm.pin_override_needed(own)
    realm.pin_realm(own)
    mine = (own / realm.OVERRIDE).read_text(encoding="utf-8")
    assert mine.count("AC_ALE_ENABLED") == 1 and mine.count("environment:") == 1, "mod-ale is not added twice"
    assert realm.DATABASE_IMAGE in mine and "lua51" in mine and 'AC_WARDEN_ENABLED: "0"' in mine
    # A service that already names its own image or build is refused, never guessed.
    other = tmp_path / "other"
    other.mkdir()
    body = "services:\n  ac-database:\n    image: mysql:8.4\n"
    (other / realm.OVERRIDE).write_text(body, encoding="utf-8")
    with pytest.raises(RuntimeError, match="by hand"):
        realm.pin_realm(other)
    assert (other / realm.OVERRIDE).read_text(encoding="utf-8") == body


def test_compose_refuses_a_registry_image_without_a_digest(tmp_path, monkeypatch):
    """SECURITY.md SC-023: an image pulled from a registry is pinned by digest."""
    root = tmp_path / "ac"
    root.mkdir()
    realm.ensure_local_env(root)
    services = _compose_services(root)
    services["ac-database"]["image"] = "mysql:8.4"
    services["ac-worldserver"]["image"] = "acore/ac-wotlk-worldserver:master"
    services["ac-worldserver"]["build"] = {"args": {"CMAKE_EXTRA_OPTIONS": "-DLUA_VERSION=lua51"}}
    monkeypatch.setattr(realm, "_run", lambda *a, **kw:
                        SimpleNamespace(stdout=json.dumps({"services": services})))
    with pytest.raises(RuntimeError, match="ac-database.*mysql:8.4.*digest.*--approve-local-setup"):
        realm.check_compose(root)
    services["ac-database"]["image"] = realm.DATABASE_IMAGE
    realm.check_compose(root)
    services["ac-worldserver"]["build"] = {"args": {}}
    with pytest.raises(RuntimeError, match="Lua 5.1"):
        realm.check_compose(root)


# --- FR-11.14: setup pulls the CI-built realm images by digest ---------------------------------

def _setup_offline(tmp_path, monkeypatch, *, build_realm):
    """Run an approved setup with every step that touches git, Docker or a client stubbed."""
    original, target, root = fixture_paths(tmp_path)
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(stdout="")

    def clone(where):
        where.mkdir(parents=True)
        (where / "docker-compose.yml").write_text("services: {}\n")
    monkeypatch.setattr(realm, "_run", run)
    monkeypatch.setattr(realm, "check_tools", lambda: None)
    monkeypatch.setattr(realm, "clone_azerothcore", clone)
    monkeypatch.setattr(realm, "install_mod_ale", lambda where: None)
    monkeypatch.setattr(realm, "check_compose", lambda where: None)
    monkeypatch.setattr(db_guard, "verify_database_healthy", lambda where: None)
    realm.setup(original, target, root, "deDE", tmp_path / "forge.local.toml", approve=True,
                build_realm=build_realm)
    return root, calls


def test_setup_pulls_the_prebuilt_images_by_digest_and_builds_nothing(tmp_path, monkeypatch):
    root, calls = _setup_offline(tmp_path, monkeypatch, build_realm=False)
    text = (root / realm.OVERRIDE).read_text(encoding="utf-8")
    for service, target in realm.REALM_SERVICES.items():
        image = realm.realm_image(target)
        assert image.startswith(f"ghcr.io/robinschweitz/forge-realm-{target}@sha256:")
        assert f"  {service}:\n" in text and f"    image: {image}\n" in text
    assert ["docker", "compose", "pull", "ac-database", *realm.REALM_SERVICES] in calls
    assert not any(argv[:3] == ["docker", "compose", "build"] for argv in calls), "nothing is compiled"
    assert ["docker", "compose", "up", "-d", "--no-build"] in calls
    realm.use_prebuilt_images(root)
    assert (root / realm.OVERRIDE).read_text(encoding="utf-8") == text, "applying it twice changes nothing"


def test_setup_builds_the_realm_only_when_asked(tmp_path, monkeypatch):
    root, calls = _setup_offline(tmp_path, monkeypatch, build_realm=True)
    assert realm.PREBUILT_MARK not in (root / realm.OVERRIDE).read_text(encoding="utf-8")
    assert ["docker", "compose", "build"] in calls
    assert not any(argv[:3] == ["docker", "compose", "pull"] for argv in calls)


def test_compose_refuses_a_realm_image_with_another_digest(tmp_path, monkeypatch):
    """SECURITY.md SC-023: a Forge realm image runs only by the digest recorded beside the pins."""
    root = tmp_path / "ac"
    root.mkdir()
    realm.ensure_local_env(root)
    services = _compose_services(root)
    services["ac-database"]["image"] = realm.DATABASE_IMAGE
    services["ac-worldserver"]["image"] = realm.realm_image("worldserver")
    services["ac-worldserver"]["build"] = {"args": {"CMAKE_EXTRA_OPTIONS": "-DLUA_VERSION=lua51"}}
    monkeypatch.setattr(realm, "_run", lambda *a, **kw:
                        SimpleNamespace(stdout=json.dumps({"services": services})))
    realm.check_compose(root)
    services["ac-worldserver"]["image"] = "ghcr.io/robinschweitz/forge-realm-worldserver@sha256:" + "0" * 64
    with pytest.raises(RuntimeError, match="not the realm image Forge pins"):
        realm.check_compose(root)
    services["ac-worldserver"]["image"] = "ghcr.io/robinschweitz/forge-realm-worldserver:latest"
    with pytest.raises(RuntimeError, match="not the realm image Forge pins"):
        realm.check_compose(root)


def test_rootless_socket_of_this_user_counts_as_local(tmp_path, monkeypatch):
    """FR-17.9, SC-012: only this user's own rootless socket; any other DOCKER_HOST is refused."""
    import os
    assert not realm.local_rootless_socket("tcp://10.0.0.5:2375")
    assert not realm.local_rootless_socket("unix:///var/run/docker.sock")
    if hasattr(os, "getuid"):
        assert not realm.local_rootless_socket(f"unix:///run/user/{os.getuid() + 1}/docker.sock")
    monkeypatch.setenv("DOCKER_HOST", "tcp://10.0.0.5:2375")
    monkeypatch.setattr(realm.shutil, "which", lambda name: "/bin/" + name)
    with pytest.raises(RuntimeError, match="DOCKER_HOST"):
        realm.check_tools()


def test_rootless_docker_runs_the_realm_services_as_container_root(tmp_path, monkeypatch):
    """FR-17.9: under rootless Docker the services run as container root, in Forge's marked blocks;
    the user's own override lines stay, and nothing is written for normal Docker."""
    (tmp_path / realm.OVERRIDE).write_text("services:\n  ac-database:\n    restart: always\n", encoding="utf-8")
    monkeypatch.setattr(realm, "local_rootless_socket", lambda host: False)
    realm.run_as_container_root(tmp_path)
    assert "user:" not in (tmp_path / realm.OVERRIDE).read_text(encoding="utf-8")
    monkeypatch.setattr(realm, "local_rootless_socket", lambda host: True)
    realm.run_as_container_root(tmp_path)
    realm.run_as_container_root(tmp_path)     # a second run adds nothing
    text = (tmp_path / realm.OVERRIDE).read_text(encoding="utf-8")
    assert "  ac-database:\n    restart: always\n" in text
    for service in ("ac-db-import", "ac-client-data-init", "ac-authserver", "ac-worldserver"):
        start = text.index(f"  {service}:\n")
        body = text[start:].split("\n  ac-", 1)[0]
        assert body.count('user: "0:0"') == 1, service
    assert text.count(realm.ROOTLESS_MARK) == 4
