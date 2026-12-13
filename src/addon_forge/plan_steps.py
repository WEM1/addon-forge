"""Execute a plan's validated steps in the client through the backend's Lua channel.

Every step type maps to one fixed Lua template filled only with values that
scenario_plan already validated (slash command shape, integers, frame names).
`hardware_click` is the backend's own real click (the browser client, FR-16.6).
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import time


SLASH_DEF = re.compile(r"""SLASH_[A-Za-z0-9_]+\s*=\s*["'](/[^"'\s]+)["']""")


class StepFailed(RuntimeError):
    pass


def addon_slash_commands(addon_dir: Path) -> set[str]:
    """Slash commands the addon itself defines (steps may only run these)."""
    found = set()
    for lua in addon_dir.rglob("*.lua"):
        if "tests" in lua.relative_to(addon_dir).parts:
            continue
        found |= {m.lower() for m in SLASH_DEF.findall(lua.read_text(encoding="utf-8", errors="replace"))}
    return found


def _code(step: dict) -> str:
    kind, value = step["type"], step["value"]
    if kind == "slash":
        command, _, rest = value.partition(" ")
        return ("local cmd, rest = " + json.dumps(command.lower()) + ", " + json.dumps(rest) + " "
                "for key, fn in pairs(SlashCmdList) do local i = 1 "
                "while _G['SLASH_' .. key .. i] do "
                "if string.lower(_G['SLASH_' .. key .. i]) == cmd then fn(rest) return 'ok' end "
                "i = i + 1 end end return 'missing'")
    if kind == "roll":
        low, high = value
        return f"RandomRoll({int(low)}, {int(high)}) return 'ok'"
    if kind == "click":
        return ("local f = ForgeTestBridge and ForgeTestBridge.frames and ForgeTestBridge.frames["
                + json.dumps(value) + "] "
                "if not f then return 'missing' end if not f:IsVisible() then return 'hidden' end "
                "if type(f.Click) ~= 'function' then return 'not_clickable' end f:Click() return 'ok'")
    if kind == "paste":
        # The client runs the box's OnTextChanged in its next frame, and not at all for the text it
        # already holds (Wow.exe 0x966580, 0x965460): a counter hooked once tells run_steps when.
        name, text = value
        n = json.dumps(name)
        return ("local b = ForgeTestBridge local f = b and b.frames and b.frames[" + n + "] "
                "if not f then return 'missing' end if not f:IsVisible() then return 'hidden' end "
                "if not f.IsObjectType or not f:IsObjectType('EditBox') then return 'not_an_editbox' end "
                "b.textChanges = b.textChanges or {} "
                "if not b.textChanges[" + n + "] then b.textChanges[" + n + "] = 0 "
                "f:HookScript('OnTextChanged', function() b.textChanges[" + n + "] = b.textChanges[" + n + "] + 1 end) end "
                "local before, same = b.textChanges[" + n + "], f:GetText() == " + json.dumps(text) + " "
                "f:SetFocus() f:SetText(" + json.dumps(text) + ") f:ClearFocus() "
                "if same then return 'ok' end return 'pending:' .. before")
    raise ValueError(f"No Lua action for step {kind!r}")


def _master_looter_code(name: str | None) -> str:
    """Make a group member (None: this client's player) master looter (FR-10.24). The name is the
    fixture bot's or the plan member's, checked by the caller, never a step's text."""
    target = "UnitName('player')" if name is None else json.dumps(name)
    return ("if not (IsRaidLeader() or IsPartyLeader()) then return 'not_leader' end "
            f"SetLootMethod('master', {target}) return 'ok'")


def _find_item_code(item_id: int) -> str:
    return ("for bag = 0, 4 do for slot = 1, GetContainerNumSlots(bag) do "
            "local link = GetContainerItemLink(bag, slot) "
            f"if link and string.match(link, 'item:(%d+)') == '{int(item_id)}' then "
            "return bag .. ':' .. slot end end end return 'missing'")


# The client's red error text (UI_ERROR_MESSAGE) around the trade request, so a
# refused trade says why ("already trading", "too far", ...); session f1527376db53.
TRADE_ERRORS_CODE = ("if not ForgeStepTradeErrors then ForgeStepTradeErrors = CreateFrame('Frame') "
                     "ForgeStepTradeErrors:SetScript('OnEvent', function(self, _, msg) "
                     "self.last = tostring(msg or '') end) end "
                     "ForgeStepTradeErrors:RegisterEvent('UI_ERROR_MESSAGE') ForgeStepTradeErrors.last = nil ")


def _initiate_code(name: str) -> str:
    # A loot window still open from the fixture's corpse blocked the trade in
    # session dcd15b9bda26: close it, and say so when the bot is out of range.
    return (TRADE_ERRORS_CODE + "for i = 1, 4 do local u = 'party' .. i if UnitName(u) == " + json.dumps(name) + " then "
            "if not CheckInteractDistance(u, 2) then return 'too_far' end "
            "if LootFrame and LootFrame:IsShown() then CloseLoot() end "
            "InitiateTrade(u) return 'ok' end end return 'no_peer'")


def _trade_state_code(name: str) -> str:
    """What the client shows when the bot saw no trade: window, loot, distance."""
    return ("local u for i = 1, 4 do if UnitName('party' .. i) == " + json.dumps(name) + " then u = 'party' .. i end end "
            "return ((TradeFrame and TradeFrame:IsShown()) and 'trade' or 'no_trade') .. ',' .. "
            "((LootFrame and LootFrame:IsShown()) and 'loot' or 'no_loot') .. ',' .. "
            "((u and CheckInteractDistance(u, 2)) and 'near' or 'far') .. ',' .. "
            "tostring(u and UnitFactionGroup(u)) .. ',' .. "
            "((u and UnitCanAttack('player', u)) and 'attackable' or 'friendly') .. ',' .. "
            "string.gsub(string.sub((ForgeStepTradeErrors and ForgeStepTradeErrors.last) or 'no_error', 1, 60), "
            "'[^%w%s%.%-]', '')")


TRADE_OPEN_CODE = "return (TradeFrame and TradeFrame:IsShown()) and 'ok' or 'closed'"


def _place_code(bag: int, slot: int, item_id: int) -> str:
    return (f"ClearCursor() PickupContainerItem({int(bag)}, {int(slot)}) ClickTradeButton(1) ClearCursor() "
            "local link = GetTradePlayerItemLink(1) "
            f"return (link and string.match(link, 'item:(%d+)') == '{int(item_id)}') and 'ok' or 'not_placed'")


def _trade_to_peer(item_id: int, peer, lua, sleep) -> str:
    """Trade one item from the graphical character's bags to the fixture bot.

    Order matters on the server: the bot must answer BEGIN_TRADE, both sides are
    unaccepted whenever an item lands, and the trade completes once both accept.
    """
    found = lua(_find_item_code(item_id))
    if not isinstance(found, str) or not re.fullmatch(r"\d:\d{1,2}", found):
        return f"item_not_in_bags:{found}"
    bag, slot = (int(x) for x in found.split(":"))
    opening = peer.send("open_trade")
    ready = peer.wait_armed(opening, timeout=10)
    if ready != "ok":
        return f"bot_not_listening:{ready}"
    started = lua(_initiate_code(peer.name))
    if started != "ok":
        return f"initiate:{started}"
    result = peer.wait(opening, timeout=20)
    if result != "ok":
        return f"bot_open:{result}:{lua(_trade_state_code(peer.name))}"
    for _ in range(20):
        if lua(TRADE_OPEN_CODE) == "ok":
            break
        sleep(0.25)
    else:
        return "trade_window_not_shown"
    placed = lua(_place_code(bag, slot, item_id))
    if placed != "ok":
        return f"place:{placed}"
    sleep(1)  # let the server's unaccept (BACK_TO_TRADE) settle before accepting
    accepting = peer.send("accept_trade")
    sleep(0.5)
    if lua("AcceptTrade() return 'ok'") != "ok":
        return "client_accept_failed"
    result = peer.wait(accepting, timeout=25)
    return "ok" if result == "ok" else f"bot_accept:{result}"


TRADE_ITEMS_CODE = ("local t = {} for i = 1, 6 do local l = GetTradePlayerItemLink(i) "
                    "local id = l and string.match(l, 'item:(%d+)') if id then t[#t + 1] = id end end "
                    "return table.concat(t, ',')")


def _trade_from_window(value: list, peer, lua, sleep) -> tuple[str, list[int] | None]:
    """FR-10.4 peer_trade_accept: the addon fills the trade window; this only opens it and accepts.

    ``["click", frame]``: the bot listens, the client clicks the addon's registered button (which
    opens the trade); ``["bot"]``: the bot opens the trade with the plan's character, which the
    3.3.5a client begins at once. Then both sides accept what the addon put in, as a player who
    checked the window would. Returns the result and the item IDs that were in the window.
    """
    if value[0] == "click":
        opening = peer.send("open_trade")
        ready = peer.wait_armed(opening, timeout=10)
        if ready != "ok":
            return f"bot_not_listening:{ready}", None
        # A loot window still open from the fixture's corpse blocks a trade (session dcd15b9bda26).
        clicked = lua("if LootFrame and LootFrame:IsShown() then CloseLoot() end "
                      + _code({"type": "click", "value": value[1]}))
        if clicked != "ok":
            return f"click:{clicked}", None
        result = peer.wait(opening, timeout=20)
    else:
        result = peer.wait(peer.send("start_trade"), timeout=20)
    if result != "ok":
        return f"bot_open:{result}:{lua(_trade_state_code(peer.name))}", None
    for _ in range(20):
        if lua(TRADE_OPEN_CODE) == "ok":
            break
        sleep(0.25)
    else:
        return "trade_window_not_shown", None
    sleep(1.5)  # the addon fills the window on TRADE_SHOW; let the server's unaccepts settle
    shown = lua(TRADE_ITEMS_CODE)
    traded = [int(i) for i in str(shown).split(",") if i.isdigit()] if isinstance(shown, str) else []
    if not traded:
        lua("CancelTrade() return 'ok'")
        return "empty_window", traded
    accepting = peer.send("accept_trade")
    sleep(0.5)
    if lua("AcceptTrade() return 'ok'") != "ok":
        return "client_accept_failed", traded
    result = peer.wait(accepting, timeout=25)
    return ("ok" if result == "ok" else f"bot_accept:{result}"), traded


def _await_text_change(name: str, before: int, lua, sleep, tries: int = 20) -> str:
    """A paste is done once the client ran the box's OnTextChanged (its next frame), as it is before
    a player's next click: up to 2 s, else `no_text_changed`."""
    code = "return ForgeTestBridge.textChanges[" + json.dumps(name) + "]"
    for _ in range(tries):
        now = lua(code)
        if isinstance(now, (int, float)) and not isinstance(now, bool) and now > before:
            return "ok"
        sleep(0.1)
    return "no_text_changed"


def _lua_string(text: str) -> str:
    """A Lua 5.1 string literal for any text: printable ASCII stays, every other byte becomes a
    decimal escape (Lua 5.1 has no unicode escape, so JSON encoding would break on German text)."""
    return '"' + "".join(chr(b) if 32 <= b < 127 and b not in (34, 92) else "\\%03d" % b
                         for b in text.encode("utf-8")) + '"'


POLL = 0.25


def _wait_until(value: list, lua, sleep, clock) -> str:
    """FR-16.17: ask the client every 0.25 s until the frame or a new chat line shows the text;
    `not_seen` after the step's seconds."""
    text, seconds = _lua_string(value[-2]), value[-1]
    if value[0] == "frame":
        code = ("local f = ForgeTestBridge and ForgeTestBridge.frames and ForgeTestBridge.frames["
                + _lua_string(value[1]) + "] if not f then return 'missing' end "
                "local ok, shown, t = pcall(function() return f:IsVisible(), f.GetText and f:GetText() end) "
                "if ok and shown and type(t) == 'string' and string.find(t, " + text + ", 1, true) "
                "then return 'ok' end return 'waiting'")
    else:
        start = lua("local b = ForgeTestBridge return b and b.chatTotal or 'no_chat_count'")
        if not isinstance(start, (int, float)) or isinstance(start, bool):
            return "no_chat_count" if start == "no_chat_count" else str(start)
        code = ("local b = ForgeTestBridge local new, n = b.chatTotal - " + str(int(start)) + ", #b.chat "
                "for i = math.max(1, n - new + 1), n do "
                "if string.find(b.chat[i], " + text + ", 1, true) then return 'ok' end end "
                "return 'waiting'")
    began = clock()
    while True:
        result = lua(code)
        if result != "waiting":
            return result
        if clock() - began >= seconds:
            return "not_seen"
        sleep(POLL)


def run_steps(steps: list[dict], pid: int, *, rpc, sleep=time.sleep, peer=None,
              screenshot=None, pids: dict | None = None, hardware_click=None, clock=time.monotonic,
              progress=None, member: str | None = None) -> list[dict]:
    """Run steps in order; stop at the first one the client did not perform.

    `rpc` is the client's Lua channel, SDK-shaped (`rpc("lua.evaluate", {"code": ...},
    expected_pid=...)`); `peer` is the master_loot fixture's bot (peer_roll, peer_trade,
    peer_say); `screenshot` saves a client page under a name and returns the file
    path. In a two-player plan `pids` maps "member" to the second client, and a step
    with "client": "member" runs there. `hardware_click(name, lua, client)` is the
    backend's real click on a registered frame (the browser backend, FR-16.6). `progress(index,
    count, step)` is called before each step (FR-6.14).
    """
    pids = {"main": pid, **(pids or {})}
    current = {"pid": pid}

    def lua(code: str):
        reply = rpc("lua.evaluate", {"code": code}, expected_pid=current["pid"])
        return reply.get("result") if isinstance(reply, dict) and reply.get("ok") is True else "client_error"

    log = []
    for index, step in enumerate(steps, 1):
        kind, value = step["type"], step["value"]
        client = step.get("client", "main")
        if client not in pids:
            error = StepFailed(f"Step {index} {kind} needs the {client} client, which is not running")
            error.log = log
            raise error
        current["pid"] = pids[client]
        if progress is not None:
            progress(index, len(steps), step)
        entry = {**step}
        began = clock()
        if kind == "wait":
            sleep(value)
            result = "ok"
        elif kind == "wait_until":
            result = _wait_until(value, lua, sleep, clock)
        elif kind == "screenshot":
            if screenshot is None:
                result = "no_screenshot_support"
            else:
                try:
                    entry["path"] = str(screenshot(value) if client == "main" else screenshot(value, client))
                    result = "ok"
                except (OSError, RuntimeError) as exc:
                    result = f"screenshot_failed:{type(exc).__name__}"
        elif kind == "hardware_click":
            result = hardware_click(value, lua, client) if hardware_click is not None else "no_hardware_input"
        elif kind == "master_looter":
            names = {"self": None, "peer": getattr(peer, "name", None), "member": member}
            if value != "self" and not names[value]:
                result = "no_fixture_peer" if value == "peer" else "no_member"
            else:
                result = lua(_master_looter_code(names[value]))
        elif kind in ("instance_boss_kill", "instance_shard_kill"):
            # The icc25_instance fixture (FR-10.23, FR-10.25): its bot kills the boss inside the instance.
            result = getattr(peer, kind)(value) if peer is not None else "no_fixture_peer"
        elif kind == "forge_boss":
            # The boss_fight fixture (FR-10.8): its bot asks Forge's server script.
            result = peer.forge_boss(value) if peer is not None else "no_fixture_peer"
        elif kind in ("boss_kill", "boss_target", "chest_open", "quest_add", "shard_kill"):
            # The boss_loot fixture (FR-10.19): its bot and the graphical client together.
            result = getattr(peer, kind)(value) if peer is not None else "no_fixture_peer"
        elif kind in ("peer_roll", "peer_trade", "peer_trade_accept", "peer_say"):
            if peer is None:
                result = "no_fixture_peer"
            elif kind == "peer_trade_accept":
                result, traded = _trade_from_window(value, peer, lua, sleep)
                if traded is not None:
                    entry["traded"] = traded
            elif kind == "peer_roll":
                result = peer.roll(*value)
            elif kind == "peer_say":
                result = peer.say(*value)
            else:
                result = _trade_to_peer(value, peer, lua, sleep)
        else:
            result = lua(_code(step))
            if kind == "paste" and isinstance(result, str) and result.startswith("pending:"):
                result = _await_text_change(value[0], int(result.split(":", 1)[1]), lua, sleep)
        entry["result"] = result
        entry["seconds"] = round(clock() - began, 1)   # FR-16.15: evidence only
        log.append(entry)
        if result != "ok":
            error = StepFailed(f"Step {index} {kind} {value!r} failed: {result}")
            error.log = log
            raise error
    return log
