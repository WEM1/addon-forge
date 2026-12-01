# Browser backend (wotlk-client)

A second live backend that needs no `Wow.exe`, owns no desktop and runs
headless (REQUIREMENTS.md section 16, SECURITY.md SC-027). The client is
[robinschweitz/wotlk-client](https://github.com/robinschweitz/wotlk-client)
(MIT): Blizzard's own FrameXML from your installed client, run on Lua 5.1 in a
headless Chromium, talking the 3.3.5a protocol to Forge's realm through a small
Node gateway on `127.0.0.1`. Since 2026-12-01 it is the only live test, the
release gate included (FR-16.12): Forge no longer starts the official client.
A plan that hits a wotlk-client gap ends as `infrastructure_error` and blocks a
release until the gap is filled in wotlk-client.

## Setup

```powershell
.venv\Scripts\forge.exe --config forge.local.toml browser setup
```

```powershell
.venv\Scripts\forge.exe --config forge.local.toml browser setup --approve-local-setup
```

The first command only lists what the second does: clone wotlk-client into
`.forge-tools/wotlk-client` at the commit Forge pins (`browser_client.PINNED_COMMIT`),
`npm ci`, generate its tables from your realm's AzerothCore source (`[realm]
source_dir`) and your test copy's `Wow.exe`, install Chromium build 1248
(Playwright 1.64.1), and check the locale's MPQs and the realm ports.
`--install-prereqs` lets it install Node (winget) when it is missing. Then set in `forge.local.toml`:

```toml
[client]
automation_backend = "browser"

[browser]
client_dir = "F:/addon-forge/.forge-tools/wotlk-client"
locale = "deDE"          # or enGB; wotlk-client runs only these
# auth_port = 3724, world_port = 8085 (Forge's realm), chromium = "<path>" (optional)
```

The test logins are the vault's `main` and `member` slots (`forge client login
save`), handed to the gateway only through its environment.

## Running a plan

```powershell
.venv\Scripts\forge.exe --config forge.local.toml agent session examples\RaidLedger-window-acceptance.json --approve-fixtures
```

Same plan format, same gates, same bridge report and same judgement as the real
client. Each session gets its own ports, browser profiles and folders under
`.forge-runs/browser/<run id>/` (add-ons, `WTF`, process logs), so several can
run at once. Evidence: `<run id>.json`, `<run id>.png`, `step-*.png` and the
client's Lua errors in the result. The session logs out (SavedVariables are
written to the run's `WTF` folder) and ends only the processes it started.

Refused before anything starts (`infrastructure_error`, naming them): `peers`
and the SDK observer. The realm fixtures `master_loot`, `raid_lead` and
`boe_loot` and the `peer_*` steps run here too: the fixture's Lua goes through
the page, and the corpse opens by Lua `InteractUnit` or, failing that, a real
right click on it (`camera` to the unit, then `click-unit`). A call to a client function wotlk-client lacks raises
`<name> is not implemented in wotlk-client`; such a run ends as
`infrastructure_error`, because it says nothing about the addon (FR-16.8).

## Verification matrix

| Behaviour | Offline (tests) | Live |
|---|---|---|
| Add-on loading from a folder, TOC fields, list API, `local name, ns = ...` (FR-16.2) | wotlk-client `tests/addons.test.ts` | Yes: session `1870879b8c96` (RaidLedger and the bridge), and a manual check on wotlk-client `d12b931` |
| SavedVariables read before `ADDON_LOADED`, written at logout (FR-16.3) | wotlk-client `tests/addons.test.ts` | Yes: written at the session's logout; read back at a second login in the manual check |
| `ReloadUI` (save, then FrameXML and add-ons again) | No | Yes: 2026-12-01, manual check on wotlk-client `1684585` (written, read back, still in the world) |
| Missing client functions and methods raise a named error (FR-16.8) | both repositories | Yes in the client (manual check: `CalendarNewEvent`, `Frame:IsDragging`); not yet as a plan's `infrastructure_error`. Placeholders raise for an add-on's own calls (offline tests; session `612d3c45d4c1` passed with the guard in place) |
| Pin and clean-checkout check (FR-16.1) | `tests/test_browser_backend.py` | Pinned checkout used; a refusal not seen live |
| Session: start, login, enter world, steps, bridge suite, judgement, logout, cleanup (FR-16.4, FR-16.6, FR-16.7, FR-16.9) | `tests/test_browser_backend.py` (a fake client) | Yes: session `1870879b8c96`, `RaidLedger-window-acceptance.json` passed (13 steps, 8 checks); slash, paste, click, wait, screenshot. `hardware_click` live in session `4ec97d9f0f60`; `roll` not yet |
| Two clients (`member`) (FR-16.10) | fake client | Yes: session `4ec97d9f0f60` (`RaidLedger-calendar-acceptance.json`; it failed correctly: the plan's raid date 25.11.2026 has passed, so RaidLedger refuses the calendar event) |
| `forge browser setup` (FR-16.11) | preview and refusal only | Yes: 2026-12-01, ready |
| Realm fixtures and `peer_*` steps (FR-16.6) | `tests/test_browser_backend.py` (a fake fixture) | `master_loot`: yes, session `14760d04920b` passed `RaidLedger-acceptance.json` (20 of 20). `raid_lead`, `boe_loot`, `peer_*` steps: not yet |
| Release runs on this backend only (FR-16.12) | `tests/test_browser_backend.py` | No release run yet |
| Windows (NFR-1.13) | | Yes |
| Linux and macOS (NFR-1.13) | Forge's tests run there | Never run |

## All RaidLedger and RaidWishlist plans (2026-12-01, wotlk-client `dcd76e0`)

24 of 31 plans passed in the browser. The rest, and why:

| Plan | Result | Cause |
|---|---|---|
| `RaidLedger-calendar-acceptance.json` | failed, 7/16 | The plan's raid date (25.11.2026) has passed (PR #89 moves it); wotlk-client has no calendar functions yet |
| `RaidLedger-raid-setup-acceptance.json` | infrastructure_error | wotlk-client lacks `IsInGuild` (named error, FR-16.8) |
| `RaidLedger-boe-popup-acceptance.json` | failed at step 1 | wotlk-client: `GameTooltip:SetHyperlink` on the BoE item breaks in the positional `string.format` (a text where a number belongs) |
| `RaidLedger-disenchanter-acceptance.json` | failed, 3/7 | Likely wotlk-client: a master-loot handout to another player (here the disenchanter) is neither confirmed (`CHAT_MSG_LOOT`) nor recorded; no Lua error |
| `RaidLedger-pass-acceptance.json` | failed, 7/12 | Same: the award to the bot's off-spec roll is not recorded |
| `RaidLedger-peer-acceptance.json` | failed at step 14 | Same: no history row for the bot's award, so the plan's click finds it hidden |
| `RaidWishlist-two-player-acceptance.json` | failed at step 17 | Same as `peer` |

All seven passed on the official client before; none is a RaidLedger or
RaidWishlist bug that this run proved. The handout gap raises no error, so
FR-16.8 cannot catch it: a client function that runs but does the wrong thing
shows only as failed checks.

Chromium runs with `--disable-features=NetworkServiceSandbox` (SECURITY.md
OD-012): on Windows the pinned build 1248's sandboxed network service cannot
read `chrome.exe`, crashes, and leaves the first page load hanging. The page
renderers stay sandboxed.

Known differences from the real client: taint is not modelled (so `ReloadUI`
and protected functions are never blocked), add-on `Bindings.xml` is reported
as an error instead of loaded, `VARIABLES_LOADED` comes before `PLAYER_LOGIN`
also at login, and the client functions that wotlk-client has only as
placeholders (its RE ledger's "stub" rows) raise only for a third-party
add-on's own calls: Blizzard's interface and calls through an add-on's XML
script handlers still get the quiet placeholder.
