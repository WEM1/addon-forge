"""`forge setup` (REQUIREMENTS.md FR-17.7): one command, each step skipped when done."""
import json
import struct
import tomllib
from pathlib import Path

import pytest

from addon_forge import forge_setup


def fake_exe(folder: Path, version=(3, 3, 5, 12340)) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    a, b, c, d = version
    data = b"MZ" + b"\0" * 64 + b"\xbd\x04\xef\xfe" + struct.pack("<3I", 0x10000, (a << 16) | b, (c << 16) | d)
    (folder / "Wow.exe").write_bytes(data)
    (folder / "Data" / "deDE").mkdir(parents=True)
    return folder


def test_file_version_reads_the_version_resource(tmp_path):
    assert forge_setup.file_version(fake_exe(tmp_path / "a") / "Wow.exe") == "3.3.5.12340"
    assert forge_setup.file_version(fake_exe(tmp_path / "b", (4, 3, 4, 15595)) / "Wow.exe") == "4.3.4.15595"
    (tmp_path / "x.exe").write_bytes(b"MZ nothing")
    assert forge_setup.file_version(tmp_path / "x.exe") is None


def test_find_clients_takes_any_335_build_but_skips_other_versions_and_test_copies(tmp_path):
    good = fake_exe(tmp_path / "Games" / "WoW335")
    other_build = fake_exe(tmp_path / "Games" / "WoW335b", (3, 3, 5, 12345))
    fake_exe(tmp_path / "Games" / "Cata", (4, 3, 4, 15595))
    fake_exe(tmp_path / "Games" / "WoW33", (3, 3, 0, 9947))
    copy = fake_exe(tmp_path / "WoW335-Forge-Test")
    (copy / ".addon-forge-test-copy.json").write_text("{}")
    assert forge_setup.find_clients([tmp_path]) == [good.resolve(), other_build.resolve()]


def test_locale_must_be_one_the_browser_client_runs(tmp_path):
    wow = fake_exe(tmp_path / "w")
    assert forge_setup.client_locale(wow) == "deDE"
    (wow / "Data" / "deDE").rmdir()
    (wow / "Data" / "frFR").mkdir()
    with pytest.raises(ValueError, match="deDE or enGB"):
        forge_setup.client_locale(wow)


def test_set_toml_keeps_other_lines_and_replaces_its_key(tmp_path):
    path = tmp_path / "forge.local.toml"
    path.write_text('# mine\n[client]\nwow_dir = "C:/W"\n\n[realm]\nsource_dir = "C:/R"\n')
    forge_setup.set_toml(path, "client", "automation_backend", '"browser"')
    forge_setup.set_toml(path, "browser", "lanes", '["lane2:Laneaa"]')
    forge_setup.set_toml(path, "browser", "lanes", '["lane2:Laneaa", "lane3:Laneab"]')
    text = path.read_text()
    assert text.startswith("# mine\n")
    data = tomllib.loads(text)
    assert data["client"] == {"wow_dir": "C:/W", "automation_backend": "browser"}
    assert data["realm"] == {"source_dir": "C:/R"}
    assert data["browser"]["lanes"] == ["lane2:Laneaa", "lane3:Laneab"]
    with pytest.raises(tomllib.TOMLDecodeError):
        forge_setup.set_toml(path, "browser", "locale", "not toml")
    assert tomllib.loads(path.read_text())["browser"]["lanes"]   # the broken line was never written


def test_several_or_no_clients_are_refused(tmp_path):
    with pytest.raises(ValueError, match="--wow"):
        forge_setup.run(config=tmp_path / "forge.local.toml", roots=[tmp_path / "empty"])
    fake_exe(tmp_path / "one")
    fake_exe(tmp_path / "two")
    with pytest.raises(ValueError, match="Several"):
        forge_setup.run(config=tmp_path / "forge.local.toml", roots=[tmp_path])


class World:
    """Fakes for every step; records what ran."""

    def __init__(self, tmp_path: Path, live="passed"):
        self.tmp, self.ran, self.slots, self.ports, self.browser, self.fonts = tmp_path, [], set(), False, False, False
        self.live = live
        self.now = 0.0

    def ops(self):
        def realm_setup(source, test, realm, locale, config):
            self.ran.append("realm")
            test.mkdir(parents=True, exist_ok=True)
            (test / ".addon-forge-test-copy.json").write_text(json.dumps({"source": str(source)}))
            config.write_text(f'[client]\nwow_dir = {json.dumps(test.as_posix())}\n\n'
                              f'[realm]\nsource_dir = {json.dumps(realm.as_posix())}\n')
            self.ports = True

        def create_player(cfg, account, character, slot):
            self.ran.append(f"player {slot}")
            self.slots.add(slot)

        def create_lanes(cfg):
            self.ran.append("lanes")
            self.slots.add("lane2")
            return [("lane2", "Laneaa")]

        def browser_setup(cfg, install):
            self.ran.append(f"browser install={install}")
            self.browser = True
            return {"status": "ready"}

        def fonts(cfg):
            self.ran.append("fonts")
            self.fonts = True

        def live_check(cfg, plan):
            self.ran.append(f"check {plan.name}")
            return {"status": self.live, "run_id": "abc", "summary": "PASSED"}

        def tick(seconds=1.0):
            self.now += seconds

        return {"realm_setup": realm_setup, "create_player": create_player, "create_lanes": create_lanes,
                "browser_setup": browser_setup, "fonts": fonts, "fonts_done": lambda: self.fonts,
                "port_open": lambda port: self.ports, "has_slot": lambda cfg, slot: slot in self.slots,
                "node_ok": lambda: True, "browser_current": lambda cfg: self.browser, "live_check": live_check,
                "ask": lambda q: False, "sleep": tick, "clock": lambda: self.now}


def test_preview_changes_nothing(tmp_path):
    wow = fake_exe(tmp_path / "WoW335")
    world = World(tmp_path)
    result = forge_setup.run(wow=wow, config=tmp_path / "forge.local.toml", realm=tmp_path / "ac", ops=world.ops())
    assert result["status"] == "plan_only"
    assert [s["step"] for s in result["steps"]] == ["realm", "players", "lanes", "browser", "fonts"]
    assert not any(s["done"] for s in result["steps"])
    assert result["test_copy"] == str((tmp_path / "WoW335-Forge-Test").resolve())
    assert world.ran == [] and not (tmp_path / "forge.local.toml").exists()


def test_approved_setup_runs_every_step_then_the_check_and_writes_the_config(tmp_path):
    wow = fake_exe(tmp_path / "WoW335")
    world = World(tmp_path)
    config = tmp_path / "forge.local.toml"
    result = forge_setup.run(wow=wow, config=config, realm=tmp_path / "ac", approve=True, ops=world.ops())
    assert result["status"] == "ready", result
    assert world.ran == ["realm", "player main", "player member", "lanes", "browser install=False", "fonts",
                         "check forge-example-scenario.json"]
    data = tomllib.loads(config.read_text())
    assert data["client"]["automation_backend"] == "browser"
    assert data["browser"]["locale"] == "deDE" and data["browser"]["lanes"] == ["lane2:Laneaa"]
    assert data["browser"]["client_dir"]
    assert set(result["timings"]) == {"realm", "players", "lanes", "browser", "fonts", "check"}
    assert result["check"]["run_id"] == "abc"


def test_a_second_run_skips_what_is_done(tmp_path):
    wow = fake_exe(tmp_path / "WoW335")
    world = World(tmp_path)
    config = tmp_path / "forge.local.toml"
    forge_setup.run(wow=wow, config=config, realm=tmp_path / "ac", approve=True, ops=world.ops())
    world.ran.clear()
    preview = forge_setup.run(config=config, ops=world.ops(), roots=[])   # the copy's marker names the client
    assert all(s["done"] for s in preview["steps"])
    result = forge_setup.run(config=config, approve=True, ops=world.ops(), roots=[])
    assert world.ran == ["check forge-example-scenario.json"] and result["status"] == "ready"


def test_a_failed_check_plan_is_not_ready(tmp_path):
    wow = fake_exe(tmp_path / "WoW335")
    world = World(tmp_path, live="infrastructure_error")
    result = forge_setup.run(wow=wow, config=tmp_path / "forge.local.toml", realm=tmp_path / "ac", approve=True,
                             ops=world.ops())
    assert result["status"] == "incomplete"
    assert any("infrastructure_error" in p for p in result["problems"])


def test_missing_node_is_asked_for_and_a_no_stops(tmp_path):
    wow = fake_exe(tmp_path / "WoW335")
    world = World(tmp_path)
    ops = {**world.ops(), "node_ok": lambda: False}
    with pytest.raises(RuntimeError, match="Node"):
        forge_setup.run(wow=wow, config=tmp_path / "forge.local.toml", realm=tmp_path / "ac", approve=True, ops=ops)
    assert not any(r.startswith("browser") for r in world.ran)
    asked = []
    ops["ask"] = lambda q: asked.append(q) or True
    forge_setup.run(wow=wow, config=tmp_path / "forge.local.toml", realm=tmp_path / "ac", approve=True, ops=ops)
    assert asked and "browser install=True" in world.ran


def test_a_realm_that_never_answers_times_out(tmp_path):
    wow = fake_exe(tmp_path / "WoW335")
    world = World(tmp_path)
    ops = world.ops()
    original = ops["realm_setup"]

    def silent(*args):
        original(*args)
        world.ports = False
    ops["realm_setup"] = silent
    with pytest.raises(RuntimeError, match="did not answer"):
        forge_setup.run(wow=wow, config=tmp_path / "forge.local.toml", realm=tmp_path / "ac", approve=True, ops=ops)
    assert world.ran == ["realm"]


def test_cli_previews_setup(tmp_path, capsys, monkeypatch):
    from addon_forge.cli import main
    wow = fake_exe(tmp_path / "WoW335")
    monkeypatch.setattr(forge_setup, "_ops", lambda: World(tmp_path).ops())
    code = main(["--config", str(tmp_path / "forge.local.toml"), "setup", "--wow", str(wow),
                 "--realm-dir", str(tmp_path / "ac")])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["status"] == "plan_only"


def test_an_adopted_test_copy_needs_no_source_client(tmp_path):
    """Found live 2026-12-02: an adopted copy (marker source null) made setup search the drives and
    refuse because two other 3.3.5 clients exist; the copy alone is enough."""
    copy = fake_exe(tmp_path / "wow_second")
    (copy / "Data" / "enGB").mkdir()
    (copy / ".addon-forge-test-copy.json").write_text(json.dumps({"source": None, "adopted": True}))
    fake_exe(tmp_path / "other1")
    fake_exe(tmp_path / "other2")
    config = tmp_path / "forge.local.toml"
    config.write_text(f'[client]\nwow_dir = {json.dumps(copy.as_posix())}\n\n[realm]\nsource_dir = "C:/R"\n\n'
                      '[browser]\nlocale = "enGB"\n')
    world = World(tmp_path)
    result = forge_setup.run(config=config, ops=world.ops(), roots=[tmp_path])
    assert result["status"] == "plan_only"
    assert result["client"] is None and result["test_copy"] == str(copy.resolve())
    assert result["locale"] == "enGB"   # the configured one, not the first folder in Data


def test_on_linux_setup_searches_home_games_and_opt(tmp_path, monkeypatch):
    """FR-17.9: without --wow, Linux looks in the home folder, its Games folder and /opt."""
    home = tmp_path / "home"
    in_games = fake_exe(home / "Games" / "WoW335")
    monkeypatch.setattr(forge_setup.sys, "platform", "linux")
    monkeypatch.setattr(forge_setup.Path, "home", classmethod(lambda cls: home))
    roots = forge_setup.search_roots()
    assert roots[0] == home and all(r in (home, Path("/opt")) for r in roots)
    assert forge_setup.find_clients([home]) == [in_games.resolve()]
