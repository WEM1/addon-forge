"""Bounded real server master-loot fixture for the isolated test realm.

Used by acceptance plans that list ``"fixtures": ["master_loot"]``.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path

from .agent_realm import _go_environment, _preflight
from .scenario_plan import BOSS_STEPS, FIGHT_STEPS, INSTANCE_STEPS, SAY_TEXT

CHARACTER = re.compile(r"[A-Za-z]{2,12}\Z")


def _fixture_env(password: str, port: int, target: str, folder: Path, peers: int = 1) -> dict:
    """The Go fixture's environment: the loopback realm only, no soft passes (SECURITY.md SC-014)."""
    env = _go_environment()
    env.pop("E2E_ALLOW_SOFT_PASS", None)
    env.update({
        "E2E_AUTH_ADDR": "127.0.0.1:3724",
        "E2E_AUTH_DSN": f"root:{password}@tcp(127.0.0.1:{port})/acore_auth",
        "E2E_CHAR_DSN": f"root:{password}@tcp(127.0.0.1:{port})/acore_characters",
        "E2E_WORLD_DSN": f"root:{password}@tcp(127.0.0.1:{port})/acore_world",
        "FORGE_TARGET_CHARACTER": target,
        "FORGE_PEER_COUNT": str(peers),
        "FORGE_PEER_READY": str(folder / "ready.json"),
        "FORGE_PEER_RELEASE": str(folder / "release"),
        "FORGE_PEER_LEAVE": str(folder / "request-leave"),
        "FORGE_PEER_LEFT": str(folder / "left"),
    })
    return env

# TargetUnit/InteractUnit are protected in 3.3.5 and the creature name is
# localized, so success is only claimed once the real loot window has items.
LOOT_OPEN_CODE = "return (LootFrame and LootFrame:IsShown() and GetNumLootItems()) or 0"
# An addon may hand everything out and so close the window between two polls (RaidLedger's collector:
# 130 ms, live run f05558e8620a), so the client itself notes how many items it opened with.
LOOT_WATCH_CODE = ("if not ForgeLootWatch then ForgeLootWatch = CreateFrame('Frame') "
                   "ForgeLootWatch:SetScript('OnEvent', function() ForgeLootSeen = GetNumLootItems() end) "
                   "ForgeLootWatch:RegisterEvent('LOOT_OPENED') end ForgeLootSeen = 0 return true")
LOOT_SEEN_CODE = ("if (ForgeLootSeen or 0) > 0 then return ForgeLootSeen end " + LOOT_OPEN_CODE)
# LeaveParty is not protected. Scripting the chat edit box instead (the old
# workaround) left ChatFrame1EditBox broken and raised an error every frame.
TARGET_ALIVE_CODE = "return (UnitExists('target') and not UnitIsDead('target')) and 1 or 0"
CLOSE_LOOT_CODE = "if LootFrame and LootFrame:IsShown() then CloseLoot() end return true"
# shard_kill (FR-10.19, 2026-12-07): the client notes whether a loot window held a Shadowfrost Shard
# when it opened, before an addon's master-loot hand-out could take it out of the window.
SHARD_KILLS = 5
INSTANCE_SHARD_KILLS = 10   # FR-10.25: 38 % per kill on 25-player normal
SHARD_WATCH_CODE = ("if not ForgeShardWatch then ForgeShardWatch = CreateFrame('Frame') "
                    "ForgeShardWatch:SetScript('OnEvent', function() for i = 1, GetNumLootItems() do "
                    "local link = GetLootSlotLink(i) if link and string.find(link, 'item:50274:', 1, true) then "
                    "ForgeShardSeen = true end end end) ForgeShardWatch:RegisterEvent('LOOT_OPENED') end "
                    "ForgeShardSeen = false return 'ok'")
SHARD_SEEN_CODE = "return ForgeShardSeen == true"
LEAVE_PARTY_CODE = "if GetNumPartyMembers() > 0 or GetNumRaidMembers() > 0 then LeaveParty() end return true"


def _corpse_names(state: dict, fallback: str = "Forge Loot Boss") -> list[str]:
    """Validated corpse names from the fixture (localized first)."""
    names = state.get("names")
    clean = [n for n in names if isinstance(n, str) and 0 < len(n) <= 64
             and not any(ord(c) < 32 or c in '"\\' for c in n)] if isinstance(names, list) else []
    return list(dict.fromkeys(clean)) or [fallback]


def _target_code(name: str) -> str:
    # json.dumps(ensure_ascii=False) yields a valid Lua string for names without
    # quotes, backslashes or control characters (validated above).
    return (f"TargetUnit({json.dumps(name, ensure_ascii=False)}) "
            "return (UnitExists('target') and UnitIsDead('target')) and 1 or 0")


def _open_corpse(names: list[str], pid: int, *, rpc, interact=None,
                 loot_timeout: float = 5, target_timeout: float = 10) -> tuple[str | None, int]:
    """Target the corpse by each candidate name, then open its loot. Returns (name, items).

    A slow client learns of the corpse later than the bot kills it, so targeting is retried for
    `target_timeout` seconds (FR-10.1). Lua InteractUnit is tried first; it needs a hardware event,
    so the fallback is the backend's real right click on the targeted unit (`interact`).
    """
    targeted = None
    until = time.monotonic() + target_timeout
    while targeted is None:
        for name in names:
            reply = rpc("lua.evaluate", {"code": _target_code(name)}, expected_pid=pid)
            if reply.get("ok") is True and reply.get("result") == 1:
                targeted = name
                break
        if targeted is not None or time.monotonic() >= until:
            break
        time.sleep(0.5)
    if targeted is None:
        raise RuntimeError(f"Could not target the fixture corpse by any of {names} "
                           "(TargetUnit blocked as protected, wrong localized name, or out of range)")
    # Lua numbers arrive as JSON floats (1.0), not ints.
    opened = lambda n: isinstance(n, (int, float)) and not isinstance(n, bool) and n > 0
    rpc("lua.evaluate", {"code": LOOT_WATCH_CODE}, expected_pid=pid)
    rpc("lua.evaluate", {"code": "InteractUnit('target') return true"}, expected_pid=pid)
    items = _poll_lua(LOOT_SEEN_CODE, pid, opened, timeout=min(loot_timeout, 2), rpc=rpc)
    if opened(items):
        return targeted, int(items)
    if interact is None:
        raise RuntimeError(f"Targeted corpse {targeted!r}, but InteractUnit did not open loot "
                           "and the backend cannot click the unit")
    interact()
    items = _poll_lua(LOOT_SEEN_CODE, pid, opened, timeout=loot_timeout, rpc=rpc)
    if not opened(items):
        raise RuntimeError(f"Targeted corpse {targeted!r}, but neither InteractUnit nor a right click "
                           "on it opened loot (out of range or corpse not lootable)")
    return targeted, int(items)


# The invite can land in any StaticPopup slot (the idle-logout dialog often holds
# slot 1), and PARTY_INVITE declines itself when hidden unaccepted, so find it by
# its dialog type instead of assuming StaticPopup1.
FIND_INVITE_CODE = "return StaticPopup_Visible('PARTY_INVITE') or ''"
VISIBLE_POPUPS_CODE = ("local t = {} for i = 1, 4 do local f = _G['StaticPopup' .. i] "
                       "if f and f:IsShown() then t[#t + 1] = tostring(f.which) end end "
                       "return table.concat(t, ',')")
POPUP_NAME = re.compile(r"StaticPopup[1-4]")


def _accept_invite(pid: int, *, rpc, screenshot=None, timeout: float = 10):
    """Accept the fixture's party invite in whichever popup slot holds it."""
    name = _poll_lua(FIND_INVITE_CODE, pid, lambda n: isinstance(n, str) and bool(POPUP_NAME.fullmatch(n)),
                     timeout=timeout, rpc=rpc)
    if not isinstance(name, str) or not POPUP_NAME.fullmatch(name):
        shown = rpc("lua.evaluate", {"code": VISIBLE_POPUPS_CODE}, expected_pid=pid).get("result")
        raise RuntimeError(f"Group invite popup did not appear (visible popups: {shown or 'none'})")
    image = screenshot() if screenshot else None
    clicked = rpc("lua.evaluate", {"code": f"local b = _G['{name}Button1'] "
                                           "if b and b:IsShown() then b:Click() return true end return false"},
                  expected_pid=pid)
    if clicked.get("ok") is not True or clicked.get("result") is not True:
        raise RuntimeError(f"Could not click accept on the group invite in {name}")
    return image


def _leave_party(pid: int, *, rpc) -> None:
    """Best-effort cleanup so no fixture bot stays in the GUI character's party."""
    try:
        rpc("lua.evaluate", {"code": LEAVE_PARTY_CODE}, expected_pid=pid)
    except (OSError, RuntimeError, ValueError):
        pass


def wait_party_empty(pid: int, *, rpc, timeout: float = 5.0, step: float = 0.25, clock=None,
                     sleep=None) -> None:
    """After LeaveParty(), wait until the client counts no party members (FR-10.26).

    Leaving can take the client longer than a second after a failed plan; fail closed when the
    party is still there after `timeout` or the client cannot answer."""
    clock, sleep = clock or time.monotonic, sleep or time.sleep
    deadline = clock() + timeout
    while True:
        reply = rpc("lua.evaluate", {"code": "return GetNumPartyMembers()"}, expected_pid=pid)
        count = reply.get("result") if reply.get("ok") is True else None
        if isinstance(count, (int, float)) and not isinstance(count, bool) and count == 0:
            return
        if clock() >= deadline:
            raise RuntimeError("Graphical test character is still in a party before fixture start")
        sleep(step)


def _read_state(path: Path) -> dict | None:
    """Return the fixture handshake, or None while it is absent or mid-write."""
    try:
        if path.is_symlink() or path.stat().st_size > 4096:
            raise RuntimeError("Untrusted or oversized loot fixture state")
        state = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, PermissionError, ValueError, UnicodeError):   # Windows refuses a file another process holds; callers ask again
        return None
    return state if isinstance(state, dict) else None


def _wait_for_status(path: Path, status: str, proc, *, timeout: float, clock=time.monotonic,
                     sleep=time.sleep) -> dict:
    deadline = clock() + timeout
    while True:
        state = _read_state(path)
        if state is not None and state.get("status") == status:
            return state
        if proc.poll() is not None:
            raise RuntimeError(f"Loot fixture exited before reporting {status!r}")
        if clock() >= deadline:
            seen = state.get("status") if state else None
            raise RuntimeError(f"Loot fixture did not report {status!r} within {timeout:.0f}s "
                               f"(last status={seen!r})")
        sleep(0.2)


def _poll_lua(code: str, pid: int, accept, *, timeout: float, rpc):
    """Poll a constant Lua expression until ``accept(result)``; return the last result."""
    until = time.monotonic() + timeout
    result = None
    while True:
        reply = rpc("lua.evaluate", {"code": code}, expected_pid=pid)
        result = reply.get("result") if reply.get("ok") is True else None
        if accept(result) or time.monotonic() >= until:
            return result
        time.sleep(0.2)


INSTANCE_SEEN_CODE = "local _, kind, _, _, players = GetInstanceInfo() return { kind or 'none', players or 0 }"


def await_icc25(pid: int, *, rpc, timeout: float = 20) -> None:
    """FR-10.23: the plan's client must be in a 25-player raid instance, or the fixture fails. The
    character came from the open world, so the only one it can be in is the bot's Icecrown Citadel."""
    inside = lambda seen: (isinstance(seen, (list, tuple)) and len(seen) == 2
                           and seen[0] == "raid" and seen[1] == 25)
    seen = _poll_lua(INSTANCE_SEEN_CODE, pid, inside, timeout=timeout, rpc=rpc)
    if not inside(seen):
        raise RuntimeError("The plan's character is not in Icecrown Citadel (25-player)")


def replace_retrying(tmp: Path, path: Path, *, timeout: float = 5.0, clock=time.monotonic,
                     sleep=time.sleep) -> None:
    """Rename `tmp` onto `path`. Windows refuses it with PermissionError while another process (the
    polling Go fixture, a virus scanner) holds either file for a moment, so retry briefly."""
    deadline = clock() + timeout
    while True:
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if clock() >= deadline:
                raise
            sleep(0.05)


class FixturePeer:
    """The fixture's party bot, driven through numbered command files.

    The Go fixture executes ``cmd-NNN.json`` in order and answers with
    ``cmd-NNN.done.json``; actions are fixed (roll, open_trade, accept_trade, say).
    """

    ACTIONS = {"roll", "open_trade", "accept_trade", "start_trade", "say", "boss_kill", "boss_spawn", "boss_remove", "chest_spawn",
               "quest_add", "forge_boss", "instance_boss_kill"}

    def __init__(self, folder: Path, proc, name: str, *, clock=time.monotonic, sleep=time.sleep, client=None):
        if not CHARACTER.fullmatch(name or ""):
            raise RuntimeError("Loot fixture reported an invalid bot name")
        self.folder, self.proc, self.name = folder, proc, name
        self.count = 0
        self._clock, self._sleep = clock, sleep
        self.client = client   # the FixtureClient: the boss_loot steps act on the graphical client too

    def send(self, action: str, **args) -> int:
        if action not in self.ACTIONS:
            raise ValueError(f"Unknown peer action {action!r}")
        self.count += 1
        path = self.folder / f"cmd-{self.count:03d}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"action": action, **args}), encoding="utf-8")
        replace_retrying(tmp, path, clock=self._clock, sleep=self._sleep)
        return self.count

    def wait(self, number: int, timeout: float) -> str:
        return self.answer(number, timeout)["result"]

    def answer(self, number: int, timeout: float) -> dict:
        """The bot's answer to a command: its result, and what the client needs (boss_loot)."""
        done = self.folder / f"cmd-{number:03d}.done.json"
        deadline = self._clock() + timeout
        while True:
            state = _read_state(done)
            if state is not None:
                result = state.get("result")
                return {**state, "result": result if isinstance(result, str) else "bad_result"}
            if self.proc.poll() is not None:
                return {"result": "fixture_exited"}
            if self._clock() >= deadline:
                return {"result": "timeout"}
            self._sleep(0.1)

    def wait_armed(self, number: int, timeout: float) -> str:
        """Wait until the bot listens for the command's server responses."""
        armed = self.folder / f"cmd-{number:03d}.armed"
        deadline = self._clock() + timeout
        while not armed.exists():
            if (self.folder / f"cmd-{number:03d}.done.json").exists():
                return "finished_early"
            if self.proc.poll() is not None:
                return "fixture_exited"
            if self._clock() >= deadline:
                return "timeout"
            self._sleep(0.05)
        return "ok"

    def roll(self, low: int, high: int) -> str:
        return self.wait(self.send("roll", min=int(low), max=int(high)), timeout=10)

    def say(self, text: str, item: int | None = None) -> str:
        """Party chat from the bot; the Go side checks the text again (T-026)."""
        if not isinstance(text, str) or not SAY_TEXT.fullmatch(text):
            raise ValueError("peer_say text is not allowed")
        args = {"text": text} if item is None else {"text": text, "item": int(item)}
        return self.wait(self.send("say", **args), timeout=10)


    # The boss_loot steps (FR-10.19): the bot spawns, kills or removes; the graphical client
    # opens the corpse, targets the boss or right-clicks the chest. Each answers "ok" or a reason.

    def _lua(self, code: str):
        reply = self.client.rpc("lua.evaluate", {"code": code}, expected_pid=self.client.pid)
        return reply.get("result") if reply.get("ok") is True else None

    def _close_loot(self) -> bool:
        """Close a loot window still open (a corpse with items left) and confirm it is shut, so the
        window a step then sees is the new corpse's or chest's (live run b9fc8ac2331b)."""
        self._lua(CLOSE_LOOT_CODE)
        deadline = self._clock() + 5
        while True:
            if self._lua(LOOT_OPEN_CODE) == 0:
                return True
            if self._clock() >= deadline:
                return False
            self._sleep(0.2)

    def _faction(self) -> str | None:
        faction = self._lua("return (UnitFactionGroup('player'))")
        return faction if faction in ("Alliance", "Horde") else None

    def forge_boss(self, value: str) -> str:
        """The boss_fight step (FR-10.8): the bot asks Forge's server script for the next phase, or
        kills the boss; "ok" or the bot's reason."""
        if value not in FIGHT_STEPS["forge_boss"]:
            raise ValueError("Unknown forge_boss value")
        return self.wait(self.send("forge_boss", value=value), timeout=60)

    def instance_boss_kill(self, name: str) -> str:
        """The icc25_instance step (FR-10.23): the bot kills the boss in the instance; "ok" once the
        server saved the bot to it, else the bot's reason."""
        if name not in INSTANCE_STEPS["instance_boss_kill"]:
            raise ValueError("Unknown instance boss")
        return self.wait(self.send("instance_boss_kill", name=name), timeout=90)

    def boss_kill(self, name: str) -> str:
        if name not in BOSS_STEPS["boss_kill"]:
            raise ValueError("Unknown boss")
        return self._open_killed(self.answer(self.send("boss_kill", name=name), timeout=120), name)

    def _open_killed(self, answer: dict, name: str) -> str:
        """The client opens the corpse of the boss the bot just killed."""
        if answer["result"] != "ok":
            return answer["result"]
        if not self._close_loot():
            return "old_loot_open"
        try:
            _open_corpse(_corpse_names(answer, name), self.client.pid, rpc=self.client.rpc,
                         interact=self.client.interact)
        except RuntimeError:
            return "loot_not_opened"
        return "ok"

    def quest_add(self, name: str) -> str:
        """The bot gives the plan's character one of the fixed Shadowmourne quests (FR-10.19)."""
        if name not in BOSS_STEPS["quest_add"]:
            raise ValueError("Unknown quest")
        return self.wait(self.send("quest_add", name=name), timeout=30)

    def shard_kill(self, name: str) -> str:
        """Kill a 25-player heroic boss and open its corpse until the client saw a Shadowfrost Shard
        in the loot window, at most SHARD_KILLS times (proposed by WEM1, accepted by the owner, 2026-12-07)."""
        if name not in BOSS_STEPS["shard_kill"]:
            raise ValueError("Unknown boss")
        return self._kill_until_shard(lambda: self.boss_kill(name), SHARD_KILLS)

    def instance_shard_kill(self, name: str) -> str:
        """The icc25_instance step (FR-10.25): the instance's own boss, killed and looted until the
        client saw a Shadowfrost Shard, at most INSTANCE_SHARD_KILLS times."""
        if name not in INSTANCE_STEPS["instance_shard_kill"]:
            raise ValueError("Unknown instance boss")
        return self._kill_until_shard(lambda: self._instance_kill(name), INSTANCE_SHARD_KILLS)

    def _instance_kill(self, name: str) -> str:
        answer = self.answer(self.send("instance_boss_kill", name=name), timeout=90)
        if answer["result"] == "ok":
            # The server summons no player inside an instance, so the character walks from its
            # arrival spot to the corpse.
            try:
                self.client.walk_to_unit(answer["entry"])
            except Exception as exc:   # BrowserError: no path, or the corpse is not in sight
                return f"corpse_not_reached: {exc}"[:200]
        return self._open_killed(answer, name)

    def _kill_until_shard(self, kill, times: int) -> str:
        for _ in range(times):
            if self._lua(SHARD_WATCH_CODE) != "ok":
                return "shard_watch_failed"
            result = kill()
            if result != "ok":
                return result
            if self._lua(SHARD_SEEN_CODE) is True:
                return "ok"
        return "no_shard"

    def boss_target(self, name: str) -> str:
        if name not in BOSS_STEPS["boss_target"]:
            raise ValueError("Unknown boss")
        faction = self._faction()
        if faction is None:
            return "no_faction"
        answer = self.answer(self.send("boss_spawn", name=name, faction=faction), timeout=60)
        if answer["result"] != "ok":
            return answer["result"]
        targeted = None
        for each in _corpse_names(answer, name):
            code = (f"TargetUnit({json.dumps(each, ensure_ascii=False)}) "
                    "return (UnitExists('target') and not UnitIsDead('target')) and 1 or 0")
            if _poll_lua(code, self.client.pid, lambda n: n == 1, timeout=5, rpc=self.client.rpc) == 1:
                targeted = each
                break
        # By name the client may not know the boss yet (live run 0a0e61d4ae39): click it, as a player would.
        entry = answer.get("entry")
        select = getattr(self.client, "select_unit", None)
        if targeted is None and select is not None and type(entry) is int and 1 <= entry <= 999999:
            try:
                select(entry)
            except Exception:   # BrowserError: covered or off the screen; the step says not_targeted
                pass
            deadline = self._clock() + 3
            while targeted is None:
                if self._lua(TARGET_ALIVE_CODE) == 1:
                    targeted = "click"
                elif self._clock() >= deadline:
                    break
                else:
                    self._sleep(0.2)
        # The addon notes the boss on PLAYER_TARGET_CHANGED; hold the target a moment all the same.
        self._sleep(2)
        removed = self.wait(self.send("boss_remove", name=name, faction=faction), timeout=60)
        if targeted is None:
            return "not_targeted"
        return removed

    def chest_open(self, name: str) -> str:
        if name not in BOSS_STEPS["chest_open"]:
            raise ValueError("Unknown chest")
        faction = self._faction()
        if faction is None:
            return "no_faction"
        answer = self.answer(self.send("chest_spawn", name=name, faction=faction), timeout=60)
        if answer["result"] != "ok":
            return answer["result"]
        entry = answer.get("entry")
        if type(entry) is not int or not 1 <= entry <= 999999:
            return "bad_entry"
        if self.client.use_object is None:
            return "no_object_click"
        if not self._close_loot():
            return "old_loot_open"
        self._lua(LOOT_WATCH_CODE)
        try:
            self.client.use_object(entry)
        except Exception as exc:   # BrowserError: the step fails with what covered it, the run keeps its evidence
            text = str(exc)
            return "object_covered:" + text.split(": ", 1)[-1][:400] if "covered" in text else "object_click_failed"
        # The opening spell takes a cast time before the server answers with the loot.
        opened = lambda n: isinstance(n, (int, float)) and not isinstance(n, bool) and n > 0
        items = _poll_lua(LOOT_SEEN_CODE, self.client.pid, opened, timeout=15, rpc=self.client.rpc)
        return "ok" if opened(items) else "loot_not_opened"


def _stop(proc, release: Path) -> None:
    release.touch()
    try:
        proc.wait(timeout=25)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)


PLAN = {"fixture": "master_loot", "changes": [
    "Creates one temporary AzerothGhost bot and a temporary party with the graphical test character",
    "Revives the graphical test character (and the member character) first if they are dead, and again after the kill (the creature can hit them before it dies)",
    "Spawns, kills and cleans up Forge Loot Boss (creature 9500002), Forge's own boss that drops only the "
    "fixture item (FR-10.22; written once from agent_scenarios/sql/forge_loot_bosses.sql, a new realm "
    "needs one worldserver restart)",
    "Kills a new creature (at most 8 kills) until the corpse holds no other item of uncommon "
    "quality or better beside the fixture item, so a plan's roll lands on it",
    "Designates the graphical character as master looter for Abyssal Crest (item 20513)",
    "Keeps the real master-loot window open while the plan's bridge suite runs",
    "Lets peer_roll / peer_trade / peer_say plan steps make the bot /rnd, accept a trade "
    "or say a checked text (with an item link it builds) in party chat"],
    "limitations": ["Uses the client's Lua channel for invite acceptance",
                    "Targets the corpse by its client-locale name (from the world DB) with protected "
                    "TargetUnit; opens loot with InteractUnit or, failing that, one press of a "
                    "temporarily bound CTRL-SHIFT-F12 interact key (previous binding restored)",
                    "Does not automate a player vote or award"]}

# The boe_loot option: Forge's BoE boss always drops a bind-on-equip item and
# nothing else (FR-10.22); the Go fixture checks its loot row before spawning.
BOE_PLAN_CHANGES = [
    "Spawns, kills and cleans up Forge BoE Boss (creature 9500003) instead of Forge Loot Boss",
    "Designates the graphical character as master looter for Lionfur Armor (item 17922, "
    "uncommon, binds when equipped; its only drop, at 100%)"]
BOE_LIMITATIONS: list[str] = []


RAID_PLAN_CHANGE = ("Raises the plan's characters to level 80 (they stay there) and turns the bot's party into "
                    "a raid (raid_group)")

INSTANCE_PLAN_CHANGES = [
    "Kills no creature at the start (icc25_instance): turns the bot's party into a raid at the 25-player "
    "normal difficulty and brings the bot and the character into Icecrown Citadel (map 631)",
    "Raises the character to level 80 (Icecrown Citadel's entry level); it stays at 80",
    "The plan's instance_boss_kill step: the bot kills Lord Marrowgar (36612) in the instance, which saves "
    "the bot and the character to it",
    "The plan's quest_add and instance_shard_kill steps: the character gets the Shadowmourne quest (taken back "
    "at the end) and is brought to Festergut or Rotface; the bot kills the boss, at most 10 times, until a "
    "Shadowfrost Shard drops, and the client opens the corpse as master looter",
    "At the end, also on failure: brings both back to the open world, then removes their Icecrown Citadel "
    "25-player locks (.instance unbind 631 1 on each, selected). Does the same before it enters, for a run "
    "that was killed, and reads the character's locks from the realm database to check that none is left"]
INSTANCE_LIMITATIONS = ["Only Lord Marrowgar, Festergut and Rotface, and only the 25-player normal difficulty",
                        "No real boss fight: the bot kills the boss with .damage"]

BOSS_PLAN_CHANGES = [
    "Kills no creature at the start (boss_loot): the plan's boss_kill steps spawn and kill Icecrown "
    "Citadel bosses next to the character, boss_target steps spawn a living boss for the client to "
    "target and remove it, and chest_open steps spawn a boss chest for the client to open",
    "Revives the graphical character after each boss kill and target (a level-83 boss can hit it)",
    "Copies Forge's reviewed server script forge_boss_chests.lua into the realm's mod-ale lua_scripts "
    "(only Forge's own files) and unlocks each spawned chest with it: it clears the chest's "
    "not-selectable flag, as the instance script does when the boss dies",
    "Removes every boss and chest it spawned when the fixture ends"]
BOSS_LIMITATIONS = ["Open world, not the instance: no chest location, no real boss fight",
                    "10-player normal loot, the realm's own"]


FIGHT_PLAN_CHANGES = [
    "Kills no creature at the start (boss_fight): writes Forge's own creature Forge Test Boss (entry "
    "9500001, deDE Forge-Testboss) once to the realm's world database from the reviewed "
    "agent_scenarios/sql/forge_boss_fight.sql (INSERT IGNORE only; a new entry needs one worldserver "
    "restart)",
    "Copies Forge's reviewed server script forge_boss_fight.lua into the realm's mod-ale lua_scripts "
    "(only Forge's own files); it steers the boss: phase 1 at the start, the plan's forge_boss steps "
    "set its health just below 66% or 33%, and it yells and switches spell (Frostbolt, Fireball, "
    "Shadow Bolt, rank 1) in the client's language",
    "Spawns the boss beside the graphical character, where it attacks the character; forge_boss kill "
    "kills it (no loot)",
    "Removes the boss and revives the graphical character when the fixture ends, also when the plan fails"]
FIGHT_LIMITATIONS = ["Phases change by plan steps, not by real damage",
                     "One yell language per fight: the graphical character's"]


def fixture_plan(*, boe: bool = False, boss: bool = False, fight: bool = False, instance: bool = False,
                 raid: bool = False) -> dict:
    """What the fixture changes, for the plan preview and the result."""
    if raid:
        plan = fixture_plan(boe=boe, boss=boss, fight=fight, instance=instance)
        return {**plan, "changes": plan["changes"][:1] + [RAID_PLAN_CHANGE] + plan["changes"][1:]}
    if instance:
        changes = [c for c in PLAN["changes"] if "Crimson Templar" not in c and "Abyssal Crest" not in c
                   and "(at most 8 kills)" not in c]
        return {**PLAN, "fixture": "icc25_instance", "changes": changes[:1] + INSTANCE_PLAN_CHANGES + changes[1:],
                "limitations": PLAN["limitations"] + INSTANCE_LIMITATIONS}
    if fight:
        changes = [c for c in PLAN["changes"] if "Forge Loot Boss" not in c and "Abyssal Crest" not in c
                   and "(at most 8 kills)" not in c]
        return {**PLAN, "fixture": "boss_fight", "changes": changes[:1] + FIGHT_PLAN_CHANGES + changes[1:],
                "limitations": PLAN["limitations"] + FIGHT_LIMITATIONS}
    if boss:
        changes = [c for c in PLAN["changes"] if "Forge Loot Boss" not in c and "Abyssal Crest" not in c
                   and "(at most 8 kills)" not in c]
        return {**PLAN, "fixture": "boss_loot", "changes": changes[:1] + BOSS_PLAN_CHANGES + changes[1:],
                "limitations": PLAN["limitations"] + BOSS_LIMITATIONS}
    if not boe:
        return PLAN
    changes = [c for c in PLAN["changes"] if "Forge Loot Boss" not in c and "Abyssal Crest" not in c]
    return {**PLAN, "changes": changes[:1] + BOE_PLAN_CHANGES + changes[1:],
            "limitations": PLAN["limitations"] + BOE_LIMITATIONS}


@dataclass
class FixtureClient:
    """What the fixture does on the game clients: fixed Lua (`rpc`, SDK-shaped, routed by `pid`),
    the real right click on the targeted unit when Lua InteractUnit cannot open it (`interact`),
    and screenshots."""

    rpc: object
    pid: int
    member_pid: int | None
    screenshot: object                      # (path, role) -> path
    interact: object = None
    use_object: object = None               # (entry) -> None: a real right click on a game object
    select_unit: object = None              # (entry) -> None: a real left click on a unit, to target it
    walk_to_unit: object = None             # (entry) -> None: the character walks to a unit


@contextmanager
def master_loot_fixture(cfg, *, character: str, output: Path, member: str | None = None, lead: bool = False,
                        boe: bool = False, boss: bool = False, fight: bool = False, instance: bool = False,
                        raid: bool = False, client: FixtureClient,
                        lane: int = 1):
    """Hold a real master-loot window open on the graphical client for the duration.

    `client` is the backend's FixtureClient (the browser session builds it).
    """
    if not CHARACTER.fullmatch(character):
        raise ValueError("Invalid test character")
    if type(lane) is not int or not 1 <= lane <= 40:
        raise ValueError("A lane is 1-40")
    if not cfg.realm_dir:
        raise RuntimeError("Set [realm] source_dir in forge.local.toml")
    if member and (not CHARACTER.fullmatch(member) or member == character):
        raise ValueError("Invalid member character")
    rpc, pid, member_pid = client.rpc, client.pid, client.member_pid
    output.mkdir(parents=True, exist_ok=True)
    realm = cfg.realm_dir.resolve()
    password, port = _preflight(realm, runner=getattr(cfg, "fixtures", "docker"))
    # boss_loot unlocks its chests with Forge's reviewed server script (FR-10.13, FR-10.19);
    # mod-ale reloads a changed script by itself.
    if fight and (boss or boe):
        raise ValueError("boss_fight brings its own boss; use it without boss_loot and boe_loot")
    scripts = []
    if boss or fight:   # boss_fight's boss is steered by forge_boss_fight.lua (FR-10.8)
        from .realm_scripts import install
        scripts = install(realm)
    if member_pid:
        rpc("lua.evaluate", {"code": LEAVE_PARTY_CODE}, expected_pid=member_pid)
    left = rpc("lua.evaluate", {"code": LEAVE_PARTY_CODE}, expected_pid=pid)
    if left.get("ok") is not True:
        raise RuntimeError("The client could not submit stale-party cleanup")
    wait_party_empty(pid, rpc=rpc)
    locale = rpc("lua.evaluate", {"code": "return GetLocale()"}, expected_pid=pid).get("result")
    with tempfile.TemporaryDirectory(prefix="forge-loot-") as temp:
        folder = Path(temp)
        ready, release = folder / "ready.json", folder / "release"
        env = _fixture_env(password, port, character, folder)
        env.update({"FORGE_LOOT_READY": str(ready), "FORGE_LOOT_RELEASE": str(release),
                    "FORGE_LOOT_COMMANDS": str(folder),
                    "FORGE_MEMBER_CHARACTER": member or "",
                    "FORGE_LEAD_TO_TARGET": "1" if lead else "",
                    "FORGE_RAID_GROUP": "1" if raid else "",
                    "FORGE_LOOT_BOE": "1" if boe else "",
                    "FORGE_LOOT_BOSS": "1" if boss else "",
                    "FORGE_BOSS_FIGHT": "1" if fight else "",
                    "FORGE_ICC25": "1" if instance else "",
                    "FORGE_LANE": str(int(lane)),   # FR-16.21: the lane's own fixture spot
                    "FORGE_CLIENT_LOCALE": locale if isinstance(locale, str) and locale.isalpha() else "enUS"})
        with (output / "loot-fixture.log").open("wb+") as log:
            from .go_runner import command, remove
            argv, child, container, cwd = command(
                ["test", "-tags=e2e", "-run", "^TestLootRollFixture$", "-count=1", "-v",
                 "-timeout", "600s" if boss or fight or instance else "420s", "-p", "1", "-parallel", "1"], env,
                module=Path(__file__).resolve().parents[2] / "agent_scenarios", folder=folder,
                runner=getattr(cfg, "fixtures", "docker"))
            proc = subprocess.Popen(argv, cwd=cwd, env=child, stdout=log, stderr=subprocess.STDOUT)
            try:
                try:
                    invited = _wait_for_status(ready, "invite_sent", proc, timeout=55)
                    # The bot repeats the invite while a cross-map summon loads (FR-10.17).
                    invite_image = _accept_invite(pid, rpc=rpc, screenshot=lambda: client.screenshot(
                        output / "loot-invite.png", "main"), timeout=45)
                    if member_pid:
                        _wait_for_status(ready, "member_invite_sent", proc, timeout=55)
                        _accept_invite(member_pid, rpc=rpc, screenshot=lambda: client.screenshot(
                            output / "loot-invite-member.png", "member"))
                    # icc25_instance: the bot and the character go into the instance first (FR-10.23).
                    state = _wait_for_status(ready, "master_loot_ready", proc, timeout=150 if instance else 80)
                    if raid:   # FR-10.24: the client must see the raid, or the plan tests a party
                        size = _poll_lua("return GetNumRaidMembers()", pid,
                                         lambda n: isinstance(n, (int, float)) and n > 1, timeout=10, rpc=rpc)
                        if not isinstance(size, (int, float)) or size < 2:
                            raise RuntimeError("The party did not become a raid")
                    if instance:
                        await_icc25(pid, rpc=rpc)
                    corpse, items = None, 0
                    try:
                        if not (boss or fight or instance):   # boss_loot / boss_fight / icc25: no corpse
                            corpse, items = _open_corpse(
                                _corpse_names(state, "Forge BoE Boss" if boe else "Forge Loot Boss"), pid, rpc=rpc,
                                interact=client.interact)
                    finally:
                        image = client.screenshot(output / "loot-open.png", "main")
                except Exception as exc:
                    log.flush()
                    log.seek(0)
                    tail = log.read()[-4000:].decode("utf-8", "replace")
                    raise RuntimeError(str(exc) + "\nFixture log:\n" + tail) from exc
                yield {**fixture_plan(boe=boe, boss=boss, fight=fight, instance=instance, raid=raid),
                       **({"server_scripts_written": scripts} if boss or fight else {}),
                       "item": state.get("item"), "corpse_name": corpse,
                       "loot_items": items, "screenshot": str(image), "invite_screenshot": str(invite_image),
                       "peer": FixturePeer(folder, proc, invited.get("bot"), client=client)}
            finally:
                try:
                    _stop(proc, release)
                finally:
                    remove(container)   # FR-10.21: the docker CLI ending does not stop the container
                _leave_party(pid, rpc=rpc)
                if member_pid:
                    _leave_party(member_pid, rpc=rpc)
