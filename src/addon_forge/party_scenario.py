"""The party fixture (REQUIREMENTS.md FR-10.11): the graphical character in one party with 1-4 bots.

Used by acceptance plans that list ``"fixtures": ["party"]`` with ``"peers": 1-4``. The bots are
AzerothGhost protocol clients started by the reviewed Go test ``TestPartyFixture``
(``agent_scenarios/party_test.go``); nothing in the plan reaches the realm (SECURITY.md SC-014).
"""
from contextlib import contextmanager
from pathlib import Path
import subprocess
import tempfile
import time

from .agent_realm import _preflight
from .loot_scenario import (CHARACTER, LEAVE_PARTY_CODE, _accept_invite, _fixture_env, _leave_party, _poll_lua,
                            _stop, _wait_for_status)

PARTY_COUNT_CODE = "return GetNumPartyMembers()"
MODULE = Path(__file__).resolve().parents[2] / "agent_scenarios"


def fixture_plan(peers: int) -> dict:
    """What the fixture changes, for the plan preview and the result."""
    return {"fixture": "party", "changes": [
        f"Creates {peers} temporary AzerothGhost bots (level 20 human warriors) on the loopback realm",
        "Dissolves the graphical character's old group and summons it to the first bot in the open world",
        "The first bot invites the graphical character (again every 8 s for 45 s); the client accepts the "
        "invite popup found by its name, then the other bots join",
        "When the plan ends the bots dissolve the group and log out, and the client leaves any party"],
        "limitations": ["Uses the client's Lua channel for invite acceptance",
                        "The bots stand still and do nothing during the plan"]}


def _command(args, env, folder, runner):
    from .go_runner import command
    return command(args, env, module=MODULE, folder=folder, runner=runner)


def _count(pid: int, rpc) -> int | None:
    reply = rpc("lua.evaluate", {"code": PARTY_COUNT_CODE}, expected_pid=pid)
    value = reply.get("result") if reply.get("ok") is True else None
    # Lua numbers arrive as JSON floats (1.0).
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


@contextmanager
def party_fixture(cfg, *, character: str, peers: int, output: Path, client, lane: int = 1):
    """Hold the graphical character in a party with `peers` bots for the duration."""
    if not CHARACTER.fullmatch(character):
        raise ValueError("Invalid test character")
    if type(peers) is not int or not 1 <= peers <= 4:
        raise ValueError("The party fixture takes 1-4 peers")
    if type(lane) is not int or not 1 <= lane <= 40:
        raise ValueError("A lane is 1-40")
    if not getattr(cfg, "realm_dir", None):
        raise RuntimeError("Set [realm] source_dir in forge.local.toml")
    rpc, pid = client.rpc, client.pid
    output.mkdir(parents=True, exist_ok=True)
    password, port = _preflight(cfg.realm_dir.resolve(), runner=getattr(cfg, "fixtures", "docker"))
    if rpc("lua.evaluate", {"code": LEAVE_PARTY_CODE}, expected_pid=pid).get("ok") is not True:
        raise RuntimeError("The client could not submit stale-party cleanup")
    time.sleep(1)
    if _count(pid, rpc) != 0:
        raise RuntimeError("Graphical test character is still in a party before fixture start")
    with tempfile.TemporaryDirectory(prefix="forge-party-") as temp:
        folder = Path(temp)
        env = _fixture_env(password, port, character, folder, peers=peers)
        env["FORGE_LANE"] = str(lane)
        ready, release = Path(env["FORGE_PEER_READY"]), Path(env["FORGE_PEER_RELEASE"])
        with (output / "party-fixture.log").open("wb+") as log:
            argv, child, container, cwd = _command(
                ["test", "-tags=e2e", "-run", "^TestPartyFixture$", "-count=1", "-v",
                 "-timeout", "420s", "-p", "1", "-parallel", "1"], env, folder, getattr(cfg, "fixtures", "docker"))
            proc = subprocess.Popen(argv, cwd=cwd, env=child, stdout=log, stderr=subprocess.STDOUT)
            fixture: dict = {}
            try:
                try:
                    _wait_for_status(ready, "invite_sent", proc, timeout=90)
                    image = _accept_invite(pid, rpc=rpc, timeout=45, screenshot=lambda: client.screenshot(
                        output / "party-invite.png", "main"))
                    state = _wait_for_status(ready, "party_ready", proc, timeout=90)
                    count = _poll_lua(PARTY_COUNT_CODE, pid, lambda n: n == peers, timeout=10, rpc=rpc)
                    count = int(count) if isinstance(count, (int, float)) and not isinstance(count, bool) else count
                    if count != peers:
                        raise RuntimeError(f"The client counts {count} party members, expected {peers}")
                except Exception as exc:
                    log.flush()
                    log.seek(0)
                    tail = log.read()[-4000:].decode("utf-8", "replace")
                    raise RuntimeError(str(exc) + "\nFixture log:\n" + tail) from exc
                names = [n for n in state.get("names", []) if isinstance(n, str) and CHARACTER.fullmatch(n)]
                fixture.update(fixture_plan(peers), peers=names, party_count=count,
                               invite_screenshot=str(image) if image else None)
                yield fixture
            finally:
                try:
                    _stop(proc, release)
                finally:
                    from .go_runner import remove
                    remove(container)
                _leave_party(pid, rpc=rpc)
                # AC-02: the result says whether the client is out of the party after the cleanup.
                if fixture:
                    try:
                        fixture["cleanup"] = {"party_count_after": _count(pid, rpc)}
                    except (OSError, RuntimeError, ValueError) as exc:
                        fixture["cleanup"] = {"error": str(exc)}
