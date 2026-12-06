from pathlib import Path
"""Test-copy marker and vault safeguards for the SDK login."""
from unittest.mock import Mock
import pytest

from addon_forge.config import Config
from addon_forge import vault as vault_module


def cfg(tmp_path):
    game = tmp_path / "test-wow"
    game.mkdir()
    (game / "Wow.exe").touch()
    (game / vault_module.TEST_MARKER).write_text("{}")
    return Config(wow_dir=game)


def test_refuses_unmarked_wow(tmp_path):
    game = tmp_path / "unmarked"
    game.mkdir()
    (game / "Wow.exe").touch()
    with pytest.raises(RuntimeError, match="marked"):
        vault_module._test_copy(game)


def test_password_saved_only_to_vault(tmp_path, monkeypatch, capsys):
    config = cfg(tmp_path)
    vault = Mock()
    monkeypatch.setattr(vault_module, "_vault", lambda: vault)
    vault_module.save_credentials(config.wow_dir, "FORGETEST", read_password=lambda _: "SuperSecret12")
    assert vault.set_password.call_count == 2
    assert vault.set_password.call_args.args[-1] == "SuperSecret12"
    assert "SuperSecret12" not in capsys.readouterr().out
    assert sorted(p.name for p in config.wow_dir.iterdir()) == sorted(["Wow.exe", vault_module.TEST_MARKER])


def test_missing_vault_entry_fails_closed(tmp_path, monkeypatch):
    vault = Mock()
    vault.get_password.return_value = None
    monkeypatch.setattr(vault_module, "_vault", lambda: vault)
    with pytest.raises(RuntimeError, match="No stored local test account"):
        vault_module._credentials(cfg(tmp_path).wow_dir)


def test_member_slot_has_its_own_vault_entry(tmp_path, monkeypatch):
    config = cfg(tmp_path)
    vault = Mock()
    monkeypatch.setattr(vault_module, "_vault", lambda: vault)
    vault_module.save_credentials(config.wow_dir, "FORGEMEMBER", read_password=lambda _: "Member12345", slot="member")
    main = vault_module._vault_service(config.wow_dir)
    member = vault_module._vault_service(config.wow_dir, "member")
    assert member == main + "-member"
    assert {c.args[0] for c in vault.set_password.call_args_list} == {member}
    with pytest.raises(ValueError):
        vault_module._vault_service(config.wow_dir, "other")


@pytest.mark.parametrize("runner", ["host", "docker"])
def test_member_account_fixture_gets_the_password_only_by_environment(tmp_path, monkeypatch, runner):
    from types import SimpleNamespace
    from addon_forge import go_runner, local_account, agent_realm
    monkeypatch.setattr(agent_realm, "_preflight", lambda realm, **kwargs: ("dbpw", 13306))
    monkeypatch.setattr(go_runner, "remove", lambda name, **_: None)
    seen, saved = {}, {}
    def run(argv, *, cwd, env, capture_output, text, timeout, check):
        seen.update(argv=argv, env=env)
        result = env["FORGE_MEMBER_RESULT"]
        if runner == "docker":   # the container's /forge is the run folder mounted from the PC
            mount = next(argv[i + 1] for i, a in enumerate(argv) if a == "-v" and argv[i + 1].endswith(":/forge"))
            result = mount[:-len(":/forge")] + result[len("/forge"):]
        Path(result).write_text('{"character": "Raidmember"}', encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="ok")
    def save(wow, account, *, read_password, slot):
        saved.update(account=account, password=read_password(""), slot=slot)
    cfg = SimpleNamespace(realm_dir=tmp_path, wow_dir=tmp_path, fixtures=runner)
    name = local_account.create_member_account(cfg, "FORGEMEMBER", "Raidmember", run=run, save=save)
    assert name == "Raidmember"
    password = seen["env"]["FORGE_MEMBER_PASSWORD"]
    assert len(password) == 16 and password not in " ".join(seen["argv"])
    assert "dbpw" not in " ".join(seen["argv"])
    assert saved == {"account": "FORGEMEMBER", "password": password, "slot": "member"}


def test_failed_member_fixture_saves_nothing_and_redacts(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from addon_forge import local_account, agent_realm
    monkeypatch.setattr(agent_realm, "_preflight", lambda realm, **kwargs: ("dbpw", 13306))
    def run(argv, *, cwd, env, **_):
        return SimpleNamespace(returncode=1, stdout="login failed for " + env["FORGE_MEMBER_PASSWORD"])
    def save(*a, **k):
        pytest.fail("credentials must not be saved after a failed fixture")
    cfg = SimpleNamespace(realm_dir=tmp_path, wow_dir=tmp_path)
    with pytest.raises(RuntimeError) as failure:
        local_account.create_member_account(cfg, "FORGEMEMBER", "Raidmember", run=run, save=save)
    assert "<redacted>" in str(failure.value)
    with pytest.raises(ValueError):
        local_account.create_member_account(cfg, "FORGEMEMBER", "raid member", run=run, save=save)


def test_the_main_test_player_is_created_the_same_way(tmp_path, monkeypatch):
    """FR-10.7: `local-realm create-player --slot main` makes the plans' own character, so a new user
    needs no game client to set up live tests."""
    from types import SimpleNamespace
    from addon_forge import cli, local_account, agent_realm
    monkeypatch.setattr(agent_realm, "_preflight", lambda realm, **kwargs: ("dbpw", 13306))
    saved = {}
    def run(argv, *, cwd, env, capture_output, text, timeout, check):
        Path(env["FORGE_MEMBER_RESULT"]).write_text('{"character": "Test"}', encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="ok")
    def save(wow, account, *, read_password, slot):
        saved.update(account=account, slot=slot)
    cfg = SimpleNamespace(realm_dir=tmp_path, wow_dir=tmp_path, fixtures="host")
    assert local_account.create_member_account(cfg, "FORGETEST", "Test", run=run, save=save, slot="main") == "Test"
    assert saved == {"account": "FORGETEST", "slot": "main"}
    with pytest.raises(ValueError, match="slot"):
        local_account.create_member_account(cfg, "FORGETEST", "Test", run=run, save=save, slot="other")
    calls = []
    monkeypatch.setattr(local_account, "create_member_account",
                        lambda cfg, account, character, slot="member", **_: calls.append(slot) or character)
    monkeypatch.setattr(cli, "load_config", lambda path: cfg)
    assert cli.main(["local-realm", "create-player", "--account-name", "FORGETEST", "--character", "Test"]) == 0
    assert cli.main(["local-realm", "create-member", "--account-name", "FORGEMEMBER", "--character", "Raidmember"]) == 0
    assert calls == ["main", "member"]


def test_vault_refuses_plaintext_backends_on_linux(monkeypatch):
    """FR-17.9, SC-011: on Linux only the Secret Service or KWallet; a plaintext keyring is refused."""
    import sys
    import types
    fake = types.ModuleType("keyring")
    monkeypatch.setitem(sys.modules, "keyring", fake)
    monkeypatch.setattr(vault_module.sys, "platform", "linux")
    for module in ("keyrings.alt.file", "keyring.backends.fail", "keyring.backends.Windows"):
        fake.get_keyring = lambda module=module: type("Keyring", (), {"__module__": module})()
        with pytest.raises(RuntimeError, match="plaintext"):
            vault_module._vault()
    for module in ("keyring.backends.SecretService", "keyring.backends.kwallet"):
        fake.get_keyring = lambda module=module: type("Keyring", (), {"__module__": module})()
        assert vault_module._vault() is fake
    monkeypatch.setattr(vault_module.sys, "platform", "sunos5")
    with pytest.raises(RuntimeError, match="Linux desktop vault"):
        vault_module._vault()
