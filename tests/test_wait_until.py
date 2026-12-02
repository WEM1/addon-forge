"""FR-16.17: `wait_until` ends when the client shows the text, and fails loudly when it never does."""
import pytest
from lupa import LuaRuntime

from addon_forge.plan_steps import StepFailed, run_steps
from addon_forge.scenario_plan import validate_plan

BASE = {"version": 1, "addon": "X1", "character": "Testchar", "peers": 0, "observer": "bridge",
        "checks": [{"type": "player_in_world", "value": True}]}


def test_wait_until_steps_are_strictly_validated():
    ok = validate_plan({**BASE, "steps": [
        {"type": "wait_until", "value": ["frame", "RaidLedgerStatus", "Gewinner", 30]},
        {"type": "wait_until", "value": ["chat", "gewinnt", 12.5]}]})
    assert [s["value"][0] for s in ok["steps"]] == ["frame", "chat"]
    for bad in (["frame", "RaidLedgerStatus", "x"], ["frame", "x'] os.exit()", "x", 5],
                ["frame", "RaidLedgerStatus", "", 5], ["frame", "RaidLedgerStatus", "a\nb", 5],
                ["chat", "x" * 121, 5], ["chat", "x", 0], ["chat", "x", 61], ["chat", "x", True],
                ["chat", "x", "5"], ["screen", "x", 5], ["chat", "x"], "chat", {"chat": "x"}):
        with pytest.raises(ValueError):
            validate_plan({**BASE, "steps": [{"type": "wait_until", "value": bad}]})
    with pytest.raises(ValueError, match="180"):
        validate_plan({**BASE, "steps": [{"type": "wait", "value": 60}] * 3
                       + [{"type": "wait_until", "value": ["chat", "x", 1]}]})


class Client:
    """The step's Lua runs in real Lua 5.1 against a minimal bridge: registered frames and the
    bridge's chat buffer with its running count (wow/ForgeTestBridge/Core.lua)."""

    def __init__(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            ForgeTestBridge = { frames = {}, chat = {}, chatTotal = 0 }
            function addFrame(name, visible, text)
                ForgeTestBridge.frames[name] = { IsVisible = function() return visible end,
                                                 GetText = function() return text end }
            end
            function say(line)
                table.insert(ForgeTestBridge.chat, line)
                ForgeTestBridge.chatTotal = ForgeTestBridge.chatTotal + 1
                if #ForgeTestBridge.chat > 40 then table.remove(ForgeTestBridge.chat, 1) end
            end""")
        self.codes, self.ticks = [], []

    def rpc(self, method, params=None, *, expected_pid):
        self.codes.append(params["code"])
        result = self.lua.execute(params["code"])
        return {"ok": True, "result": result}

    def run(self, value, during=()):
        """Run one wait_until step; `during` holds Lua to run at each 0.25 s tick."""
        clock = {"now": 0.0}
        script = list(during)

        def sleep(seconds):
            self.ticks.append(seconds)
            clock["now"] += seconds
            if script:
                self.lua.execute(script.pop(0))
        return run_steps([{"type": "wait_until", "value": value}], 9, rpc=self.rpc, sleep=sleep,
                         clock=lambda: clock["now"])


def test_a_frame_wait_ends_as_soon_as_the_visible_frame_shows_the_text():
    client = Client()
    client.lua.execute("addFrame('RaidLedgerStatus', true, 'Würfeln läuft')")
    log = client.run(["frame", "RaidLedgerStatus", "Gewinner", 30],
                     during=["", "addFrame('RaidLedgerStatus', false, 'Gewinner: Flobot')",
                             "addFrame('RaidLedgerStatus', true, 'Gewinner: Flobot')"])
    assert log[0]["result"] == "ok" and client.ticks == [0.25, 0.25, 0.25]
    assert log[0]["seconds"] == 0.8   # 0.75 s, rounded to 0.1
    # German text, quotes and a backslash reach Lua 5.1 intact.
    umlaut = Client()
    umlaut.lua.execute("addFrame('RaidLedgerStatus', true, 'Würfeln läuft \"x\" \\\\ y')")
    assert umlaut.run(["frame", "RaidLedgerStatus", 'läuft "x" \\ y', 5])[0]["result"] == "ok"
    assert umlaut.ticks == []


def test_a_chat_wait_sees_only_lines_that_arrived_after_the_step_started():
    client = Client()
    for i in range(45):   # the buffer is full and already holds an old matching line
        client.lua.execute(f"say('line {i}: Flobot gewinnt')" if i == 44 else f"say('line {i}')")
    log = client.run(["chat", "gewinnt", 10], during=["say('noise')", "say('Testchar gewinnt Crest')"])
    assert log[0]["result"] == "ok" and len(client.ticks) == 2


def test_a_text_that_never_shows_fails_the_step_as_not_seen():
    client = Client()
    client.lua.execute("addFrame('RaidLedgerStatus', true, 'Würfeln läuft')")
    with pytest.raises(StepFailed, match="not_seen") as failed:
        client.run(["frame", "RaidLedgerStatus", "Gewinner", 2])
    assert failed.value.log[0]["result"] == "not_seen" and sum(client.ticks) == pytest.approx(2)
    client = Client()
    with pytest.raises(StepFailed, match="missing"):
        client.run(["frame", "Unregistered", "x", 2])
    with pytest.raises(StepFailed, match="not_seen"):
        Client().run(["chat", "gewinnt", 1])
