# The local test realm

`forge setup` ([getting-started.md](getting-started.md), step 5) sets the realm up for you. This page
says what that part does, and how to check, repair or stop the realm afterwards. The commands are for
Windows PowerShell in the Forge checkout; on Linux use `.venv/bin/forge`.

**Needs:** Docker Desktop with Linux containers, running (on Linux: your own rootless Docker), Git,
free disk space for a copy of your client and the realm images, and a legally owned WoW 3.3.5a client (`Wow.exe`, German or English).
No Go and no compiler: the realm images and the fixtures' Go come as pinned Docker images.

## What setup does

The examples below use `C:\Games\WoW` for your client. Forge never changes that folder.

1. **Fetches the server.** Official AzerothCore and mod-ale (server Lua) at the commits Forge pins,
   into `azerothcore-wotlk` beside your Forge checkout (`--realm-dir` picks another folder). Everyone
   gets the same server (REQUIREMENTS.md NFR-1.12). An existing checkout must already be at the pinned
   commit; Forge refuses another one and never moves it.
2. **Pulls the realm images** that Addon Forge's CI built at those commits, by digest from
   `ghcr.io` (FR-11.14). Nothing is compiled on your PC. `--build-realm` (on `forge local-realm
   setup`) builds them here instead, which takes an hour or more.
3. **Keeps the realm on your PC.** A random database password goes into the checkout's `.env`
   (private, never shown). The database (3306), auth (3724) and world (8085) ports bind only to
   `127.0.0.1`; the SOAP console port is not published at all (SECURITY.md SC-012, SC-024).
   `docker compose config` must confirm this before anything starts.
4. **Copies your client** to `C:\Games\WoW-Forge-Test` (`--test-wow` picks another folder), without
   your own `WTF` settings, `Cache`, screenshots and logs. A marker file makes it Forge's test copy;
   Forge acts only on marked copies (SC-006). The copy's `realmlist.wtf` points to `127.0.0.1`
   (a backup stays beside it).
5. **Starts the realm** and waits until the database accepts its password before the importer and
   the world server start. The first start imports the databases and takes several minutes.

`forge setup` then creates the test players `Test` (account `FORGETEST`) and `Raidmember`
(`FORGEMEMBER`) and one lane player, with generated passwords kept only in Windows Credential Manager
(Linux: the Secret Service), and writes `forge.local.toml`.

## Check and stop

```powershell
.venv\Scripts\forge local-realm status
```

```powershell
.venv\Scripts\forge local-realm logs
```

```powershell
.venv\Scripts\forge local-realm stop
```

`status` lists the containers; `ac-worldserver` must be `running`. `logs` shows the last lines of the
world server, auth server and importer. `stop` stops the containers and keeps the databases; `forge
local-realm start` starts them again without rebuilding anything. Every command takes
`--realm-dir` when the realm is not beside the checkout.

## Repairs

**Port 3306 is taken** (Windows reports a bind error for `127.0.0.1:3306`, often a local MySQL): do
not rebuild and do not delete volumes. Publish the database on another port instead:

```powershell
.venv\Scripts\forge local-realm start --db-port 13306 --approve-port-change
```

It keeps the password, the volumes and the container's own port 3306, and changes only the port on
your PC. If 13306 is taken too, pick another free high port.

**A test player is missing** (for example after a new realm): create it again; its generated password
goes straight to the vault and is never shown:

```powershell
.venv\Scripts\forge local-realm create-player --slot main --account-name FORGETEST --character Test
```

**Single steps of `forge setup`** stay available for repairs: `forge local-realm setup` (only the
realm and the test copy; it previews without `--approve-local-setup`, and takes `--source-wow
"C:\Games\WoW"` and `--test-wow`), `forge local-realm create-lanes`, `forge browser setup` and
`forge api fonts`.

**An existing separate test copy without Forge's marker** is used only when you say so with
`--adopt-existing-test-wow`. Be sure it is a copy and not the client you play with.

## The database password and its volume

The MySQL image uses the password from `.env` only when it creates a new database volume. If `.env`
is lost while the volume stays, a new password would lock Forge out. So Forge refuses to make a new
password over an existing volume it does not know, and it stops with a message when the database
rejects the password, before the importer or the world server start. Keep `.env` private and never
post it. Forge never deletes volumes, resets passwords or runs `docker compose down -v` (SC-013).

## Boundaries

- The realm is for testing on your own PC only. Nothing listens beyond `127.0.0.1`.
- Your own client, its `WTF` settings and its accounts are never read or changed.
- An interrupted `forge setup` resumes where it stopped: run it again.
- `docker compose down -v` erases the realm's databases: Forge never runs it, and you only should if
  you want to start the realm from scratch.
