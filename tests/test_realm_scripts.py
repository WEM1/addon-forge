"""Forge's server Lua scripts for mod-ale (FR-10.13, FR-10.19, SC-014)."""
import re
from pathlib import Path

import pytest

from addon_forge import realm_scripts
from addon_forge.lua51 import syntax_error

OVERRIDE = """services:
  ac-worldserver:
    environment:
      AC_ALE_ENABLED: "1"
      AC_ALE_SCRIPT_PATH: "/azerothcore/env/dist/lua_scripts"
      AC_ALE_AUTO_RELOAD: "1"
    volumes:
      - ./env/dist/lua_scripts:/azerothcore/env/dist/lua_scripts
"""


def realm(tmp_path, override=OVERRIDE):
    (tmp_path / "env" / "dist" / "lua_scripts").mkdir(parents=True)
    (tmp_path / "docker-compose.override.yml").write_text(override)
    return tmp_path


def test_scripts_are_copied_and_another_projects_script_is_left_alone(tmp_path):
    root = realm(tmp_path)
    folder = root / "env" / "dist" / "lua_scripts"
    (folder / "raidguide_szenen.lua").write_text("-- raid-guide's")
    (folder / "forge_boss_chests.lua").write_text("-- an old copy")
    assert realm_scripts.install(root) == ["forge_boss_chests.lua", "forge_boss_fight.lua"]
    assert (folder / "forge_boss_chests.lua").read_bytes() == (realm_scripts.SOURCE / "forge_boss_chests.lua").read_bytes()
    assert (folder / "raidguide_szenen.lua").read_text() == "-- raid-guide's"
    assert realm_scripts.install(root) == [], "an unchanged script is not written again"
    assert not list(folder.glob("*.tmp"))


def test_no_copy_without_mod_ale_set_up_for_auto_reload(tmp_path):
    with pytest.raises(RuntimeError, match="mod-ale is not set up"):
        realm_scripts.install(tmp_path)
    root = realm(tmp_path / "r", OVERRIDE.replace('      AC_ALE_AUTO_RELOAD: "1"\n', ""))
    with pytest.raises(RuntimeError, match="AC_ALE_AUTO_RELOAD"):
        realm_scripts.install(root)
    assert not (root / "env" / "dist" / "lua_scripts" / "forge_boss_chests.lua").exists()


def test_only_plain_forge_scripts_are_taken(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    (source / "forge_ok.lua").write_text("print(1)")
    (source / "other.lua").write_text("print(2)")
    assert [p.name for p in realm_scripts.scripts(source)] == ["forge_ok.lua"]
    (source / "forge_Bad-Name.lua").write_text("x")
    with pytest.raises(RuntimeError, match="Refusing"):
        realm_scripts.scripts(source)


def test_the_chest_script_compiles_and_unlocks_only_the_fixtures_chests():
    """The script is Lua 5.1; its entries are exactly the Go fixture's chests (agent_scenarios)."""
    text = (realm_scripts.SOURCE / "forge_boss_chests.lua").read_text(encoding="utf-8")
    assert syntax_error(text.encode("utf-8"), "forge_boss_chests.lua") is None
    go = (Path(realm_scripts.SOURCE).parents[1] / "agent_scenarios" / "boss_loot_test.go").read_text(encoding="utf-8")
    table = re.search(r"var bossChests = map\[string\]\[2\]uint32\{(.*?)\n\}", go, re.S).group(1)
    go_entries = {int(n) for n in re.findall(r"\b(20\d{4})\b", table)}
    lua_entries = {int(n) for n in re.findall(r"^\s+(\d{6}),", text, re.M)}
    assert lua_entries == go_entries == {201873, 202178, 202239, 201959}
    assert 'command ~= "forgechest unlock"' in text and "GetGMRank" in text
    assert "RemoveFlag(GAMEOBJECT_FLAGS, GO_FLAG_NOT_SELECTABLE)" in text
    for forbidden in ("os.", "io.", "WorldDBQuery", "CharDBQuery", "AuthDBQuery", "Execute", "Despawn", "SpawnGameObject",
                      "PerformIngameSpawn", "RunCommand"):
        assert forbidden not in text, f"the chest script must not use {forbidden}"


FIGHT_FAKES = r"""
local log = {}
local handlers = {}
function RegisterPlayerEvent(event, fn) handlers.command = fn end
function RegisterCreatureEvent(entry, event, fn) handlers[event] = fn; log[#log + 1] = "creature " .. entry end
function print() end
local function unit(name, locale)
    local u = {name = name, health = 1000, max = 1000, alive = true, events = 0}
    function u:GetDbLocaleIndex() return locale end
    function u:GetDbcLocale() return 0 end   -- live 7870d824e4aa: the server's DBC language, enUS
    function u:GetName() return self.name end
    return u
end
local players = {Testchar = unit("Testchar", 3), Enchar = unit("Enchar", 0)}
function GetPlayerByName(name) return players[name] end
local boss = unit("Forge Test Boss", 0)
function boss:GetGUIDLow() return 77 end
function boss:IsAlive() return self.alive end
function boss:GetMaxHealth() return self.max end
function boss:SetHealth(n) self.health = n end
function boss:GetVictim() return self.victim end
function boss:AttackStart(target) self.victim = target end
function boss:RemoveEvents() self.events = 0 end
function boss:RegisterEvent(fn, delay, repeats) self.events = self.events + 1; self.timer = fn end
function boss:SendUnitYell(text, language) log[#log + 1] = "yell " .. text end
function boss:CastSpell(target, spell, triggered) log[#log + 1] = "cast " .. spell .. " " .. target.name end
local function gm(rank)
    local p = unit("Flobot", 0)
    function p:GetGMRank() return rank end
    function p:GetCreaturesInRange(range, entry)
        log[#log + 1] = "range " .. range .. " " .. entry
        return {boss}
    end
    function p:SendBroadcastMessage(text) log[#log + 1] = text end
    return p
end
return log, handlers, boss, gm
"""


def _fight():
    import lupa
    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    log, handlers, boss, gm = lua.execute(FIGHT_FAKES)
    script = (realm_scripts.SOURCE / "forge_boss_fight.lua").read_text(encoding="utf-8")
    lua.execute(script)
    return lua, log, handlers, boss, gm


def test_the_fight_script_runs_the_three_phases_in_the_characters_language():
    """FR-10.8: engage, phase2 and phase3 set the health, yell in deDE or English and switch spell."""
    text = (realm_scripts.SOURCE / "forge_boss_fight.lua").read_text(encoding="utf-8")
    assert syntax_error(text.encode("utf-8"), "forge_boss_fight.lua") is None
    lua, log, handlers, boss, gm = _fight()
    command = handlers["command"]
    bot = gm(1)
    assert command(42, bot, "forgeboss engage Testchar") is False
    assert boss.victim.name == "Testchar" and boss.events == 1
    assert list(log.values())[-4:] == ["range 40 9500001", "yell Phase eins! Frost!", "cast 116 Testchar",
                                       "[ForgeBoss] engage 1"]
    command(42, bot, "forgeboss phase2 Testchar")
    assert boss.health == 650 and boss.events == 1
    assert "yell Phase zwei! Feuer!" in log.values() and "cast 133 Testchar" in log.values()
    command(42, bot, "forgeboss phase3 Enchar")
    assert boss.health == 320 and "yell Phase three! Shadow!" in log.values()
    boss.timer(1, 6000, 0, boss)
    assert list(log.values())[-1] == "cast 686 Testchar", "the timer casts the current phase's spell"
    handlers[4](4, boss)   # CREATURE_EVENT_ON_DIED
    assert boss.events == 0


def test_the_fight_script_answers_only_gms_and_known_actions():
    lua, log, handlers, boss, gm = _fight()
    command = handlers["command"]
    assert command(42, gm(0), "forgeboss engage Testchar") is False
    assert boss.victim is None and "[ForgeBoss]" not in " ".join(log.values())
    assert command(42, gm(1), "forgeboss heal Testchar") is False
    assert list(log.values())[-1] == "[ForgeBoss] unknown 0"
    command(42, gm(1), "forgeboss engage Nobody")
    assert list(log.values())[-1] == "[ForgeBoss] engage 0" and boss.victim is None
    assert command(42, gm(1), "gm on") is None, "other commands go on as before"
    text = (realm_scripts.SOURCE / "forge_boss_fight.lua").read_text(encoding="utf-8")
    for forbidden in ("os.", "io.", "WorldDBQuery", "CharDBQuery", "AuthDBQuery", "Execute", "Despawn",
                      "PerformIngameSpawn", "RunCommand", "Kill", "SpawnCreature"):
        assert forbidden not in text, f"the fight script must not use {forbidden}"


def test_the_fight_script_and_the_sql_name_the_same_creature():
    root = Path(realm_scripts.SOURCE).parents[1]
    sql = (root / "agent_scenarios" / "sql" / "forge_boss_fight.sql").read_text(encoding="utf-8")
    go = (root / "agent_scenarios" / "boss_fight_test.go").read_text(encoding="utf-8")
    lua = (realm_scripts.SOURCE / "forge_boss_fight.lua").read_text(encoding="utf-8")
    assert "local BOSS = 9500001" in lua and "const forgeBossEntry = 9500001" in go
    assert sql.count("(9500001,") == 3 and "AIName, ScriptName" in sql and "'', '');" in sql
