"""Strict, independent acceptance contracts for agent-created addons.

A plan is data only. Every check is judged from the bridge's independent
snapshot (frames, units, chat, events, watched globals, captured Lua errors),
never from the addon's own assertions alone.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

NAME = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,39}\Z")
CHARACTER = re.compile(r"[A-Za-z]{2,12}\Z")
EVENT = re.compile(r"[A-Z][A-Z0-9_]{2,63}\Z")
# An addon requirement's ID (FR-14.2): FR-RL-001, NFR-RW-001.
REQUIREMENT_ID = re.compile(r"(?:FR|NFR)-[A-Z]{1,6}-\d{3}\Z")
PATH = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}(?:\.[A-Za-z0-9_]{1,64}){0,5}\Z")
ALLOWED_SUITE = {"smoke", "peer"}
# raid_lead extends master_loot: the fixture bot then hands party leadership
# to the plan's character, like a real raid lead who invites and sorts groups.
# boe_loot extends master_loot too: the corpse is a stock creature that always
# drops a bind-on-equip item (Lionfur Armor) instead of the Abyssal Crest.
# boss_loot extends master_loot: no creature at the start; the plan's boss_kill,
# boss_target and chest_open steps bring Icecrown Citadel's loot (FR-10.19).
# boss_fight extends master_loot: Forge's own boss fights the character in three
# phases; the plan's forge_boss steps change the phase and kill it (FR-10.8).
# icc25_instance extends master_loot: a real Icecrown Citadel 25-player instance; the plan's
# instance_boss_kill step kills its boss there, which saves the character to it (FR-10.23).
# raid_group extends master_loot: the party becomes a raid before the loot (FR-10.24).
FIXTURES = {"master_loot", "raid_lead", "raid_group", "boe_loot", "boss_loot", "boss_fight", "icc25_instance", "party"}
EXTENDS_MASTER_LOOT = ("raid_lead", "raid_group", "boe_loot", "boss_loot", "boss_fight", "icc25_instance")

# type -> exact key set (besides "type")
CHECK_KEYS = {
    "frame_visible": {"value"},
    "target_player": {"value"},
    "player_in_world": {"value"},
    "party_count_at_least": {"value"},
    "frame_text_contains": {"frame", "value"},
    "global_equals": {"path", "value"},
    "global_count": {"path", "value"},
    "chat_contains": {"value"},
    "event_fired": {"value"},
    "no_lua_errors": {"value"},
}
ALLOWED_TYPE = set(CHECK_KEYS)
SDK_TYPES = {"player_in_world"}
TOP_KEYS = {"version", "addon", "character", "peers", "checks", "observer", "fixtures", "steps", "companions",
            "member", "member_addons"}
# A two-player plan names a second test character ("member", logged in on a
# second client with the member credentials). Steps and checks then take an
# optional "client": "member" to act on / observe that client.
CLIENTS = ("main", "member")
# Companions are sibling addons a scenario needs too (e.g. a raid lead's ledger
# for a members' wishlist addon): checked, deployed, and their slash commands
# usable in steps. At most this many.
MAX_COMPANIONS = 3

# Steps act in the real client between fixtures and the bridge suite. They are
# data, not code: each type maps to one fixed, validated SDK action.
SLASH = re.compile(r"/[a-z][a-z0-9]{1,19}(?: [A-Za-z0-9 _-]{1,60})?\Z")
MAX_STEPS, MAX_WAIT_TOTAL = 30, 180   # 30 steps since 2026-12-02 (FR-5.3)
PEER_STEPS = {"peer_roll", "peer_trade", "peer_trade_accept", "peer_say"}
# The boss_loot fixture's steps (FR-10.19): each names one of the fixture's own
# bosses or chests; the fixture maps the name to its creature or chest IDs.
BOSS_STEPS = {
    "boss_kill": ("lord_marrowgar", "lady_deathwhisper", "festergut", "rotface", "professor_putricide",
                  "blood_prince_council", "blood_queen_lanathel", "sindragosa",
                  # 25-player heroic (2026-12-07): the Acidic Bloods and the Shadowfrost Shard drop only here.
                  "festergut_25h", "rotface_25h", "lord_marrowgar_25h"),
    # The Shadowmourne quests the fixture bot gives the plan's character, so that loot shows (FR-10.19).
    "quest_add": ("shadowmourne_shards", "shadowmourne_blood"),
    # A 25-player heroic boss killed again until the client saw a Shadowfrost Shard, at most 5 times.
    "shard_kill": ("festergut_25h", "rotface_25h", "lord_marrowgar_25h"),
    "boss_target": ("gunship_battle", "deathbringer_saurfang", "valithria_dreamwalker"),
    "chest_open": ("gunship_armory", "deathbringers_cache", "dreamwalker_cache"),
}
# The boss_fight fixture's step (FR-10.8), in the only order a fight can take.
FIGHT_STEPS = {"forge_boss": ("phase_2", "phase_3", "kill")}
# The icc25_instance fixture's step (FR-10.23): a boss of the instance, killed by the bot.
INSTANCE_STEPS = {"instance_boss_kill": ("lord_marrowgar",),
                  # Killed and looted in the instance until the client saw a Shadowfrost Shard (FR-10.25).
                  "instance_shard_kill": ("festergut", "rotface")}
# Who the main client, leading the group, makes master looter (FR-10.24).
MASTER_LOOTERS = ("self", "peer", "member")
# peer_say text is spoken by a GM bot (SC-014, T-026): it starts with a letter,
# so it is never a GM (. !) or slash command, and holds no '|' escape.
SAY_TEXT = re.compile(r"[A-Za-z][A-Za-z0-9 ,.:!?'-]{0,59}\Z")


def _step(item: dict) -> dict:
    if not isinstance(item, dict) or set(item) != {"type", "value"}:
        raise ValueError("Each step requires exactly type and value")
    kind, value = item["type"], item["value"]
    if kind == "slash":
        if not isinstance(value, str) or not SLASH.fullmatch(value):
            raise ValueError("slash step: one addon slash command such as '/myaddon start'")
    elif kind in ("roll", "peer_roll"):
        if (not isinstance(value, list) or len(value) != 2 or any(type(v) is not int for v in value)
                or not 1 <= value[0] <= value[1] <= 10000):
            raise ValueError(f"{kind} step value must be [low, high] with 1 <= low <= high <= 10000")
    elif kind == "master_looter":
        if value not in MASTER_LOOTERS:
            raise ValueError(f"master_looter step value must be one of {list(MASTER_LOOTERS)}")
    elif kind == "peer_trade":
        if type(value) is not int or not 1 <= value <= 999999:
            raise ValueError("peer_trade step value must be the item ID to trade to the fixture's bot")
    elif kind == "peer_trade_accept":
        # FR-10.4: the addon fills the window; the step only opens it (the addon's own
        # registered button, or the bot asks) and accepts on both sides.
        if not (isinstance(value, list) and (value == ["bot"] or len(value) == 2 and value[0] == "click"
                                             and isinstance(value[1], str) and NAME.fullmatch(value[1]))):
            raise ValueError('peer_trade_accept step value must be ["click", "RegisteredFrame"] or ["bot"]')
    elif kind == "peer_say":
        if (not isinstance(value, list) or not 1 <= len(value) <= 2 or not isinstance(value[0], str)
                or not SAY_TEXT.fullmatch(value[0])
                or len(value) == 2 and (type(value[1]) is not int or not 1 <= value[1] <= 999999)):
            raise ValueError("peer_say step value must be [\"text\"] or [\"text\", itemID]; the text is "
                             "1-60 characters, starts with a letter and holds only letters, digits, spaces "
                             "and , . : ! ? ' -")
    elif kind == "paste":
        if (not isinstance(value, list) or len(value) != 2 or not isinstance(value[0], str)
                or not NAME.fullmatch(value[0]) or not isinstance(value[1], str)):
            raise ValueError("paste step value must be [\"RegisteredEditBox\", \"text\"]")
        text = value[1]
        if not 1 <= len(text) <= 1000 or "|" in text or any(
                not (32 <= ord(c) < 127 or c == "\n") for c in text):
            raise ValueError("paste text must be 1-1000 printable ASCII characters or newlines, without '|'")
    elif kind == "screenshot":
        if not isinstance(value, str) or not NAME.fullmatch(value):
            raise ValueError("screenshot step value must be a short name such as 'roll_log'")
    elif kind == "wait":
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 < value <= 60:
            raise ValueError("wait step value must be seconds in (0, 60]")
    elif kind == "wait_until":
        # FR-16.17: end as soon as a registered frame or a new chat line shows the text.
        ok = (isinstance(value, list) and (
            len(value) == 4 and value[0] == "frame" and isinstance(value[1], str) and NAME.fullmatch(value[1])
            or len(value) == 3 and value[0] == "chat"))
        seconds = value[-1] if ok else None
        if (not ok or not isinstance(seconds, (int, float)) or isinstance(seconds, bool)
                or not 0 < seconds <= 60):
            raise ValueError('wait_until step value must be ["frame", "RegisteredFrame", "text", seconds] '
                             'or ["chat", "text", seconds], with seconds in (0, 60]')
        _text(value[-2], "wait_until text")
    elif kind in INSTANCE_STEPS:
        if value not in INSTANCE_STEPS[kind]:
            raise ValueError(f"{kind} step value must be one of {', '.join(INSTANCE_STEPS[kind])}")
    elif kind in FIGHT_STEPS:
        if value not in FIGHT_STEPS[kind]:
            raise ValueError(f"{kind} step value must be one of {', '.join(FIGHT_STEPS[kind])}")
    elif kind in BOSS_STEPS:
        if value not in BOSS_STEPS[kind]:
            raise ValueError(f"{kind} step value must be one of {', '.join(BOSS_STEPS[kind])}")
    elif kind in ("click", "hardware_click"):
        if not isinstance(value, str) or not NAME.fullmatch(value):
            raise ValueError(f"{kind} step value must be a frame name registered with ForgeTestBridge")
    else:
        raise ValueError(f"Unsupported step {kind!r}; use slash, roll, wait, wait_until, click, hardware_click, paste, "
                         "screenshot, peer_roll, peer_trade, peer_trade_accept, peer_say, boss_kill, boss_target, chest_open, quest_add, "
                         "shard_kill, forge_boss or instance_boss_kill")
    return {"type": kind, "value": value}


def slash_commands(plan: dict) -> set[str]:
    return {s["value"].split(" ", 1)[0] for s in plan.get("steps", []) if s["type"] == "slash"}


def _text(value, what, limit=120):
    if not isinstance(value, str) or not value or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError(f"{what} must be a non-empty single-line string up to {limit} characters")


def _check(item: dict, peers: int) -> dict:
    if not isinstance(item, dict) or "type" not in item:
        raise ValueError("Each check needs a type")
    kind = item["type"]
    if kind not in CHECK_KEYS:
        raise ValueError(f"Unsupported independent check {kind!r}")
    # FR-14.2: any check may name the addon requirements it covers.
    covers = item.get("covers")
    if "covers" in item and (not isinstance(covers, list) or not 1 <= len(covers) <= 10
                             or len(set(covers)) != len(covers)
                             or any(not isinstance(c, str) or not REQUIREMENT_ID.fullmatch(c) for c in covers)):
        raise ValueError("covers must list 1-10 different addon requirement IDs such as FR-RL-001")
    if set(item) - {"covers"} != CHECK_KEYS[kind] | {"type"}:
        raise ValueError(f"{kind} requires exactly the keys {sorted(CHECK_KEYS[kind] | {'type'})} (and optional covers)")
    value = item["value"]
    if kind == "frame_visible":
        if not isinstance(value, str) or not NAME.fullmatch(value):
            raise ValueError("Invalid frame name")
    elif kind in ("target_player", "player_in_world", "no_lua_errors"):
        if value is not True:
            raise ValueError(f"{kind} requires true")
        if kind == "target_player" and peers == 0:
            raise ValueError("target_player requires at least one peer")
    elif kind == "party_count_at_least":
        if type(value) is not int or not 0 <= value <= 4:
            raise ValueError("party_count_at_least requires integer 0-4")
    elif kind == "frame_text_contains":
        if not isinstance(item["frame"], str) or not NAME.fullmatch(item["frame"]):
            raise ValueError("Invalid frame name")
        _text(value, "frame_text_contains value")
    elif kind == "global_equals":
        if not isinstance(item["path"], str) or not PATH.fullmatch(item["path"]):
            raise ValueError("global_equals path must be a dotted global path such as MyAddonDB.history.1.item")
        if not (value is None or isinstance(value, (bool, int, float)) or isinstance(value, str) and len(value) <= 120):
            raise ValueError("global_equals value must be a string, number, boolean or null")
    elif kind == "global_count":
        if not isinstance(item["path"], str) or not PATH.fullmatch(item["path"]):
            raise ValueError("global_count path must be a dotted global path to a table such as MyAddonDB.history")
        if type(value) is not int or not 0 <= value <= 1000:
            raise ValueError("global_count value must be an integer 0-1000")
    elif kind == "chat_contains":
        _text(value, "chat_contains value")
    elif kind == "event_fired":
        if not isinstance(value, str) or not EVENT.fullmatch(value):
            raise ValueError("event_fired value must be an event name such as LOOT_OPENED")
    clean = {k: item[k] for k in ["type", *sorted(CHECK_KEYS[kind])]}
    if covers:
        clean["covers"] = list(covers)
    return clean


def bot_name_start(lane: int = 1) -> str:
    """The first three letters of the fixture bot's name in a lane, as the Go fixture names it
    (agent_scenarios lanePrefix; the harness capitalizes its first three letters)."""
    if not 2 <= lane <= 40:
        return "Flo"
    i = lane - 2
    return "F" + chr(ord("a") + i // 26) + chr(ord("a") + i % 26)


def validate_plan(data: dict, *, lane: int = 1) -> dict:
    if isinstance(data, dict) and isinstance(data.get("character"), str):
        fixtures = data.get("fixtures") if isinstance(data.get("fixtures"), list) else []
        names = {"{character}": data["character"],
                 "{member}": data.get("member") if isinstance(data.get("member"), str) else None,
                 "{bot}": bot_name_start(lane) if "master_loot" in fixtures else None}
        data = {**data, **{key: _fill(data[key], names) for key in ("steps", "checks") if key in data}}
    if not isinstance(data, dict) or not {"version", "addon", "character", "peers", "checks"}.issubset(data) or set(data) - TOP_KEYS:
        raise ValueError(f"Plan needs version, addon, character, peers and checks; optional observer and fixtures; no other keys")
    if data["version"] != 1 or not NAME.fullmatch(str(data["addon"])):
        raise ValueError("Expected version 1 and a simple addon name")
    if not CHARACTER.fullmatch(str(data["character"])):
        raise ValueError("Expected the graphical test character name")
    observer = data.get("observer", "bridge")
    if observer not in ("bridge", "sdk"):
        raise ValueError("observer must be bridge or sdk")
    peers = data["peers"]
    if type(peers) is not int or not 0 <= peers <= 4:
        raise ValueError("peers must be 0-4")
    fixtures = data.get("fixtures", [])
    if not isinstance(fixtures, list) or len(set(fixtures)) != len(fixtures) or any(f not in FIXTURES for f in fixtures):
        raise ValueError(f"fixtures must be a list drawn from {sorted(FIXTURES)}")
    if "party" in fixtures:
        # FR-10.11: the party fixture's bots are the plan's peers, so it alone takes peers (1-4).
        if fixtures != ["party"] or not 1 <= peers <= 4 or observer != "bridge" or data.get("member") is not None:
            raise ValueError("The party fixture stands alone, with the bridge observer, peers 1-4 and no member")
    elif fixtures and (peers or observer != "bridge"):
        raise ValueError("Fixtures run with the bridge observer and peers=0")
    for extension in EXTENDS_MASTER_LOOT:
        if extension in fixtures and "master_loot" not in fixtures:
            raise ValueError(f"{extension} extends the master_loot fixture; list both")
    steps = data.get("steps", [])
    if not isinstance(steps, list) or len(steps) > MAX_STEPS:
        raise ValueError(f"steps must be a list of at most {MAX_STEPS} steps")
    member = data.get("member")
    if member is not None and (not isinstance(member, str) or not CHARACTER.fullmatch(member)
                               or member == data["character"]):
        raise ValueError("member must be a second test character name, different from character")
    if member and (observer != "bridge" or peers):
        raise ValueError("Two-player plans run with the bridge observer and peers=0")
    # Which of the plan's addons the member's character loads (a raid member
    # runs the wishlist, not the raid lead's ledger). Absent: all of them.
    member_addons = data.get("member_addons")
    if member_addons is not None:
        allowed = {data["addon"], *data.get("companions", [])}
        if (not member or not isinstance(member_addons, list) or not 1 <= len(member_addons) <= 4
                or len(set(member_addons)) != len(member_addons)
                or any(not isinstance(a, str) or a not in allowed for a in member_addons)):
            raise ValueError("member_addons must list 1-4 of the plan's addon and companions, "
                             "and needs a member")
    parsed = []
    for raw in steps:
        item, client = _split_client(raw, member, "Step")
        step = _step(item)
        if client == "member":
            if (step["type"] in PEER_STEPS or step["type"] in BOSS_STEPS or step["type"] in FIGHT_STEPS
                    or step["type"] in INSTANCE_STEPS or step["type"] == "master_looter"):
                raise ValueError(f"{step['type']} acts for the main client only")
            step["client"] = "member"
        parsed.append(step)
    steps = parsed
    if (sum(s["value"] for s in steps if s["type"] == "wait")
            + sum(s["value"][-1] for s in steps if s["type"] == "wait_until")) > MAX_WAIT_TOTAL:
        raise ValueError(f"steps may wait at most {MAX_WAIT_TOTAL} seconds in total")
    if steps and observer != "bridge":
        raise ValueError("Steps run with the bridge observer")
    if any(s["type"] in PEER_STEPS for s in steps) and "master_loot" not in fixtures:
        raise ValueError("peer_roll, peer_trade, peer_trade_accept and peer_say steps drive the master_loot fixture's bot; "
                         "add \"fixtures\": [\"master_loot\"]")
    if (any(s["type"] in BOSS_STEPS and not (s["type"] == "quest_add" and "icc25_instance" in fixtures)
            for s in steps) and "boss_loot" not in fixtures):
        raise ValueError("boss_kill, boss_target, chest_open, quest_add and shard_kill steps drive the boss_loot fixture; "
                         "add \"fixtures\": [\"master_loot\", \"boss_loot\"]")
    if "boss_loot" in fixtures and "boe_loot" in fixtures:
        raise ValueError("boss_loot and boe_loot are two different corpses; use one")
    fight = [FIGHT_STEPS["forge_boss"].index(s["value"]) for s in steps if s["type"] == "forge_boss"]
    if fight and "boss_fight" not in fixtures:
        raise ValueError("forge_boss steps drive the boss_fight fixture; "
                         "add \"fixtures\": [\"master_loot\", \"boss_fight\"]")
    if fight != sorted(set(fight)):
        raise ValueError("forge_boss steps go forward only: phase_2, phase_3, kill, each at most once")
    if "boss_fight" in fixtures and ("boss_loot" in fixtures or "boe_loot" in fixtures):
        raise ValueError("boss_fight brings its own boss; use it without boss_loot and boe_loot")
    if any(s["type"] in INSTANCE_STEPS for s in steps) and "icc25_instance" not in fixtures:
        raise ValueError("instance_boss_kill and instance_shard_kill steps drive the icc25_instance fixture; "
                         "add \"fixtures\": [\"master_loot\", \"icc25_instance\"]")
    if "icc25_instance" in fixtures and (
            {"raid_lead", "boe_loot", "boss_loot", "boss_fight"} & set(fixtures)):
        # A member may join: it stays in the open world (FR-10.23, 2026-12-14).
        raise ValueError("icc25_instance runs with master_loot alone "
                         "(no raid_lead, boe_loot, boss_loot or boss_fight)")
    if "icc25_instance" in fixtures and "raid_group" in fixtures:
        raise ValueError("icc25_instance makes its own raid; use it without raid_group")
    looters = [s["value"] for s in steps if s["type"] == "master_looter"]
    if looters and "raid_lead" not in fixtures:
        raise ValueError("master_looter steps need the main client to lead the group; "
                         "add \"fixtures\": [\"master_loot\", \"raid_lead\"]")
    if "member" in looters and not member:
        raise ValueError("master_looter member needs a plan with a member")
    companions = data.get("companions", [])
    if (not isinstance(companions, list) or len(companions) > MAX_COMPANIONS
            or len(set(companions)) != len(companions)
            or any(not isinstance(c, str) or not NAME.fullmatch(c) or c == data["addon"] for c in companions)):
        raise ValueError(f"companions must be up to {MAX_COMPANIONS} other addon folder names beside the plan")
    if companions and observer != "bridge":
        raise ValueError("Companion addons run with the bridge observer")
    checks = data["checks"]
    if not isinstance(checks, list) or not 1 <= len(checks) <= 20:
        raise ValueError("Provide 1-20 independent checks")
    clean, seen = [], set()
    for raw in checks:
        item, client = _split_client(raw, member, "Check")
        chk = _check(item, peers)
        if client == "member":
            chk["client"] = "member"
        key = json.dumps(chk, sort_keys=True)
        if key in seen:
            raise ValueError("Duplicate check")
        seen.add(key)
        clean.append(chk)
    if any(len(watch_paths({"checks": clean}, client)) > 10 for client in CLIENTS):
        raise ValueError("At most 10 global_equals and global_count paths per plan and client")
    if observer == "sdk" and (peers or any(chk["type"] not in SDK_TYPES for chk in clean)):
        raise ValueError("SDK-only observer currently supports only player_in_world with peers=0; UI/addon checks require the bridge")
    result = {"version": 1, "addon": data["addon"], "character": data["character"],
              "peers": peers, "checks": clean}
    if "observer" in data:
        result["observer"] = observer
    if fixtures:
        result["fixtures"] = list(fixtures)
    if steps:
        result["steps"] = steps
    if companions:
        result["companions"] = list(companions)
    if member:
        result["member"] = member
    if member_addons:
        result["member_addons"] = list(member_addons)
    return result


def watch_paths(plan: dict, client: str = "main") -> tuple[str, ...]:
    return tuple(dict.fromkeys(c["path"] for c in plan["checks"]
                               if c["type"] in ("global_equals", "global_count")
                               and c.get("client", "main") == client))


def _split_client(item, member, what):
    """Remove and validate an item's optional "client" key."""
    if not isinstance(item, dict):
        return item, "main"
    item = dict(item)
    client = item.pop("client", "main")
    if client not in CLIENTS:
        raise ValueError(f"{what} client must be one of {CLIENTS}")
    if client == "member" and not member:
        raise ValueError(f'{what} for the member client need a plan "member" character')
    return item, client


def load_plan(path: Path, *, character: str | None = None, lane: int = 1, member: str | None = None) -> dict:
    """Load and validate a plan; `character` and `lane` run it as another character in another
    lane (FR-16.21), which also names that lane's fixture bot ({bot}, FR-16.20); `member` runs a
    two-player plan with that lane's second player (#170); a one-player plan stays one."""
    if path.suffix.lower() != ".json" or not path.is_file():
        raise ValueError("Scenario must be an existing JSON file")
    if path.stat().st_size > 20_000:
        raise ValueError("Scenario is too large")
    data = json.loads(path.read_text(encoding="utf-8"))
    if character is not None:
        if not isinstance(data, dict) or not CHARACTER.fullmatch(character):
            raise ValueError("A lane's character must be a test character name (2-12 letters)")
        data["character"] = character
    if member is not None and isinstance(data, dict) and data.get("member"):   # one-player plans keep none
        if not CHARACTER.fullmatch(member):
            raise ValueError("A lane's member must be a test character name (2-12 letters)")
        data["member"] = member
    return validate_plan(data, lane=lane)


def literal_character(data: dict, key: str = "character") -> bool:
    """True when a raw plan writes its character's name in a step or check instead of {character}:
    such a plan is tied to that character and never runs in another lane (FR-16.20). With
    key="member", the same for its second player and {member} (#170)."""
    name = str(data.get(key) or "")
    text = json.dumps([data.get("steps", []), data.get("checks", [])], ensure_ascii=False)
    return bool(name) and re.search(r"\b" + re.escape(name) + r"\b", text) is not None


def _fill(value, names: dict):
    """{character}, {member} and {bot} in every string of a step or check (FR-16.20)."""
    if isinstance(value, str):
        for token, name in names.items():
            if token in value:
                if name is None:
                    raise ValueError(f"{token} needs the master_loot fixture" if token == "{bot}"
                                     else f"{token} needs the plan's member")
                value = value.replace(token, name)
        return value
    if isinstance(value, list):
        return [_fill(v, names) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, names) for k, v in value.items()}
    return value


def _list(value):
    return value if isinstance(value, list) else []


ADDON_IN_ERROR = re.compile(r"AddOns[\\/]+([^\\/:]+)[\\/]", re.IGNORECASE)


def split_errors(errors, owner, sources=None) -> tuple[list, list]:
    """Split captured Lua errors into (owned, foreign).

    The test client may have other addons enabled; an error raised in a
    different addon's code does not judge `owner` (one name, or several: the
    plan's addon and its companions). `sources` (bridge v4) maps each message
    to the addon the bridge found on the error's stack, and then decides alone:
    the message text is not read, since an addon can write any file name into
    it (FR-6.13, THREAT_MODEL.md T-013). Without `sources` the file path in the
    message decides. An error with no addon behind it stays owned, so
    unattributable failures still fail closed.
    """
    owners = {o.lower() for o in ((owner,) if isinstance(owner, str) else (owner or ()))}
    by_stack = sources is not None
    sources = sources if isinstance(sources, dict) else {}
    owned, foreign = [], []
    for error in _list(errors):
        if by_stack:
            source = sources.get(error) if isinstance(error, str) else None
            name = source if isinstance(source, str) and source else None
        else:
            match = ADDON_IN_ERROR.search(error) if isinstance(error, str) else None
            name = match.group(1) if match else None
        if owners and name and name.lower() not in owners | {"forgetestbridge"}:
            foreign.append(error)
        else:
            owned.append(error)
    return owned, foreign


def evaluate(plan: dict, report: dict, client: str = "main") -> dict:
    """Validate independent telemetry; no success from addon assertions alone.

    Only the checks for `client` are judged, against that client's report."""
    if not report.get("completed") or not isinstance(report.get("snapshot"), dict):
        return {"status": "infrastructure_error", "checks": [], "error": "No bridge telemetry"}
    state = report["snapshot"]
    frames = state.get("frames") if isinstance(state.get("frames"), dict) else {}
    results = []
    for chk in plan["checks"]:
        if chk.get("client", "main") != client:
            continue
        kind, val = chk["type"], chk["value"]
        if kind == "frame_visible":
            frame = frames.get(val)
            actual = frame.get("shown") if isinstance(frame, dict) else None
            passed = actual is True
        elif kind == "frame_text_contains":
            # A hidden frame keeps its last text: read it only while it is visible (FR-5.2, #175).
            frame = frames.get(chk["frame"])
            if isinstance(frame, dict) and frame.get("visible") is not True:
                actual, passed = "hidden", False
            else:
                actual = frame.get("text") if isinstance(frame, dict) else None
                passed = isinstance(actual, str) and val in actual
        elif kind == "target_player":
            actual = state.get("target", {}).get("isPlayer")
            passed = actual is True
        elif kind == "player_in_world":
            actual = state.get("player", {}).get("exists")
            passed = actual is True
        elif kind == "global_equals":
            values = state.get("values") if isinstance(state.get("values"), dict) else {}
            actual = values.get(chk["path"])
            present = chk["path"] in values
            if val is None:
                passed = actual is None  # Lua drops nil table values, so absent means nil.
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                passed = (present and isinstance(actual, (int, float))
                          and not isinstance(actual, bool) and actual == val)
            else:
                passed = present and type(actual) is type(val) and actual == val
        elif kind == "global_count":
            # Bridge v5 counts a watched table's array entries; anything else fails with what was seen.
            counts = state.get("counts") if isinstance(state.get("counts"), dict) else {}
            count = counts.get(chk["path"])
            if type(count) is int:
                actual = count
            else:
                values = state.get("values") if isinstance(state.get("values"), dict) else {}
                actual = values.get(chk["path"])
            passed = type(actual) is int and actual == val
        elif kind == "chat_contains":
            chat = _list(state.get("chat"))
            actual = next((line for line in chat if isinstance(line, str) and val in line), None)
            passed = actual is not None
        elif kind == "event_fired":
            events = state.get("events") if isinstance(state.get("events"), dict) else {}
            actual = events.get(val, 0)
            passed = type(actual) is int and actual > 0
        elif kind == "no_lua_errors":
            actual = split_errors(report.get("errors"), (plan["addon"], *plan.get("companions", ())),
                                  report.get("errorSources"))[0]
            passed = not actual
        else:
            actual = state.get("party", {}).get("count")
            passed = type(actual) is int and actual >= val
        result = {"type": kind, "expected": val, "actual": actual, "passed": passed}
        if "frame" in chk:
            result["frame"] = chk["frame"]
        if "path" in chk:
            result["path"] = chk["path"]
        if client != "main":
            result["client"] = client
        if chk.get("covers"):
            result["covers"] = list(chk["covers"])
        results.append(result)
    return {"status": "passed" if all(x["passed"] for x in results) else "failed",
            "checks": results}
