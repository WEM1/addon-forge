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
    assert realm_scripts.install(root) == ["forge_boss_chests.lua"]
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
