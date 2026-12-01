# Browser backend (wotlk-client)

A second live backend that needs no `Wow.exe`, owns no desktop and runs
headless (REQUIREMENTS.md section 16, SECURITY.md SC-027). The client is
[robinschweitz/wotlk-client](https://github.com/robinschweitz/wotlk-client)
(MIT): Blizzard's own FrameXML from your installed client, run on Lua 5.1 in a
headless Chromium, talking the 3.3.5a protocol to Forge's realm through a small
Node gateway on `127.0.0.1`. The real client stays the final acceptance:
`forge release` refuses this backend (FR-16.12).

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
`--install-prereqs` lets it install Node (winget) and the Python package
`pefile` when they are missing. Then set in `forge.local.toml`:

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

Refused before anything starts (`infrastructure_error`, naming them): realm
fixtures (`master_loot`, `raid_lead`, `boe_loot`), `peers`, the SDK observer and
the `peer_*` steps. A call to a client function wotlk-client lacks raises
`<name> is not implemented in wotlk-client`; such a run ends as
`infrastructure_error`, because it says nothing about the addon (FR-16.8).

## Verification matrix

| Behaviour | Offline (tests) | Live |
|---|---|---|
| Add-on loading from a folder, TOC fields, list API (FR-16.2) | wotlk-client `tests/addons.test.ts` | Yes: 2026-12-01, wotlk-client `d12b931`, a manual check (no Forge run ID) |
| SavedVariables read before `ADDON_LOADED`, written at logout (FR-16.3) | wotlk-client `tests/addons.test.ts` | Yes: same check, written, then read back at the next login |
| `ReloadUI` (save, then FrameXML and add-ons again) | No | Not yet |
| Missing client functions raise a named error (FR-16.8) | both repositories | Not yet |
| Pin and clean-checkout check (FR-16.1) | `tests/test_browser_backend.py` | Not yet |
| Session: start, login, enter world, steps, bridge suite, judgement, logout, cleanup (FR-16.4 to FR-16.7, FR-16.9) | `tests/test_browser_backend.py` (a fake client) | Not yet |
| Two clients (`member`) (FR-16.10) | fake client | Not yet |
| `forge browser setup` (FR-16.11) | preview and refusal only | Not yet |
| Release refuses the backend (FR-16.12) | `tests/test_browser_backend.py` | n/a |
| Linux and macOS (NFR-1.13) | Forge's tests run there | Never run |

Known differences from the real client: taint is not modelled (so `ReloadUI`
and protected functions are never blocked), add-on `Bindings.xml` is reported
as an error instead of loaded, `VARIABLES_LOADED` comes before `PLAYER_LOGIN`
also at login, and the client functions that wotlk-client has only as
placeholders (its RE ledger's "stub" rows) still do nothing.
