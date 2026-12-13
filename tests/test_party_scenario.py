"""The party fixture (FR-10.11, issue #36) without a realm: a fake Go process and a fake client."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from addon_forge import loot_scenario, party_scenario


class Client:
    """Answers the fixture's fixed Lua like the game client would."""

    def __init__(self, members_after_invite=4, popup="StaticPopup2"):
        self.members, self.after, self.popup, self.sent, self.accepted = 0, members_after_invite, popup, [], False
        self.on_accept = None

    def rpc(self, method, params, expected_pid=None):
        code = params["code"]
        self.sent.append(code)
        if code == loot_scenario.LEAVE_PARTY_CODE:
            self.members = 0
            return {"ok": True, "result": True}
        if code == loot_scenario.FIND_INVITE_CODE:
            return {"ok": True, "result": self.popup}
        if "Button1" in code:
            self.accepted = True
            if self.on_accept:
                self.on_accept()
            self.members = self.after
            return {"ok": True, "result": True}
        if code == party_scenario.PARTY_COUNT_CODE:
            return {"ok": True, "result": self.members}
        return {"ok": True, "result": None}


class Proc:
    def __init__(self, folder_of, states):
        self.folder_of, self.states, self.released = folder_of, states, False

    def poll(self):
        return None

    def wait(self, timeout=None):
        self.released = True
        return 0

    def kill(self):
        pass


def _run(tmp_path, monkeypatch, *, peers=4, client=None, states=None):
    client = client or Client(members_after_invite=peers)
    seen = {}
    monkeypatch.setattr(party_scenario, "_preflight", lambda realm, **kwargs: ("pw", 3306))
    monkeypatch.setattr(loot_scenario.time, "sleep", lambda s: None)

    def popen(argv, cwd=None, env=None, stdout=None, stderr=None):
        seen.update(argv=argv, env=env)
        ready = Path(env["FORGE_PEER_READY"])
        ready.write_text(json.dumps({"status": "invite_sent", "bot": "Fpaone"}), encoding="utf-8")
        # The bots report the full party only after the client accepted the invite.
        client.on_accept = lambda: ready.write_text(json.dumps(
            {"status": "party_ready", "names": ["Fpaone", "Fpatwo", "Fpathree", "Fpafour"][:peers]}), encoding="utf-8")
        proc = Proc(None, states)
        seen["proc"] = proc
        return proc
    monkeypatch.setattr(party_scenario.subprocess, "Popen", popen)
    monkeypatch.setattr(party_scenario, "_command",
                        lambda args, env, folder, runner: (["go", *args], env, None, folder))
    cfg = SimpleNamespace(realm_dir=tmp_path, fixtures="local")
    fixture_client = loot_scenario.FixtureClient(rpc=client.rpc, pid=1, member_pid=None,
                                                 screenshot=lambda path, role="main": path)
    return client, seen, cfg, fixture_client


def test_party_fixture_puts_the_character_with_its_peers_and_cleans_up(tmp_path, monkeypatch):
    client, seen, cfg, fixture_client = _run(tmp_path, monkeypatch, peers=4)
    with party_scenario.party_fixture(cfg, character="Forgechar", peers=4, output=tmp_path / "out",
                                      client=fixture_client) as fixture:
        assert client.accepted and client.members == 4
        assert fixture["peers"] == ["Fpaone", "Fpatwo", "Fpathree", "Fpafour"]
        assert fixture["fixture"] == "party" and fixture["party_count"] == 4
    assert seen["env"]["FORGE_PEER_COUNT"] == "4" and seen["env"]["FORGE_TARGET_CHARACTER"] == "Forgechar"
    assert "^TestPartyFixture$" in seen["argv"]
    assert seen["proc"].released                                # AC-02: the bots dissolve the group, log out
    assert fixture["cleanup"] == {"party_count_after": 0}       # and the client is in no party


def test_party_fixture_fails_closed_when_the_party_is_short(tmp_path, monkeypatch):
    client, _, cfg, fixture_client = _run(tmp_path, monkeypatch, peers=4, client=Client(members_after_invite=2))
    with pytest.raises(RuntimeError, match="2 party members, expected 4"):
        with party_scenario.party_fixture(cfg, character="Forgechar", peers=4, output=tmp_path / "out",
                                          client=fixture_client):
            pytest.fail("a short party must not reach the plan")


def test_party_invite_is_found_by_name_in_any_slot(tmp_path, monkeypatch):
    """AC-03: the idle-logout dialog may hold slot 1; the invite is accepted wherever it is."""
    client, _, cfg, fixture_client = _run(tmp_path, monkeypatch, peers=1,
                                          client=Client(members_after_invite=1, popup="StaticPopup3"))
    with party_scenario.party_fixture(cfg, character="Forgechar", peers=1, output=tmp_path / "out",
                                      client=fixture_client):
        pass
    assert any("StaticPopup3Button1" in code for code in client.sent)


@pytest.mark.parametrize("peers", [0, 5, True, "4"])
def test_party_fixture_takes_only_one_to_four_peers(tmp_path, peers):
    with pytest.raises(ValueError):
        with party_scenario.party_fixture(SimpleNamespace(realm_dir=tmp_path), character="Forgechar", peers=peers,
                                          output=tmp_path, client=None):
            pytest.fail("must not start")


def test_party_fixture_plan_names_its_changes():
    plan = party_scenario.fixture_plan(3)
    assert plan["fixture"] == "party"
    assert any("3 temporary AzerothGhost bots" in change for change in plan["changes"])


def test_the_example_party_plan_asks_for_a_full_party():
    """Issue #36 AC-01: the live plan's check is the full party of four peers."""
    from addon_forge.scenario_plan import load_plan
    plan = load_plan(Path(__file__).resolve().parents[1] / "examples" / "forge-party-scenario.json")
    assert plan["fixtures"] == ["party"] and plan["peers"] == 4
    assert {"type": "party_count_at_least", "value": 4} in [{k: c[k] for k in ("type", "value")} for c in plan["checks"]]


def test_party_fixture_waits_for_a_stale_party_to_empty(tmp_path, monkeypatch):
    # FR-10.26: after a failed plan the client may still count its old party for a moment.
    class Stale(Client):
        def __init__(self):
            super().__init__(members_after_invite=4)
            self.stale = 3

        def rpc(self, method, params, expected_pid=None):
            if params["code"] == party_scenario.PARTY_COUNT_CODE and not self.accepted and self.stale:
                self.stale -= 1
                return {"ok": True, "result": 2}
            return super().rpc(method, params, expected_pid)

    client, seen, cfg, fixture_client = _run(tmp_path, monkeypatch, client=Stale())
    with party_scenario.party_fixture(cfg, character="Forgechar", peers=4, output=tmp_path / "out",
                                      client=fixture_client) as fixture:
        assert fixture["party_count"] == 4
    assert client.stale == 0
