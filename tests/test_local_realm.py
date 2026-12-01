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
