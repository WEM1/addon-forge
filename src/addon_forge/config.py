"""Local configuration; no secrets are stored here."""
from dataclasses import dataclass
from pathlib import Path
import tomllib


@dataclass(frozen=True)
class Config:
    wow_dir: Path                              # the marked test copy whose client files the browser reads
    realm_dir: Path | None = None
    automation_backend: str = "browser"        # the only live backend (FR-16.12)
    release_addons_repo: Path | None = None    # wow-addons checkout (FR-15.1)
    release_website_repo: Path | None = None   # raid-website checkout (FR-15.5)
    # Browser backend (FR-16): a wotlk-client checkout, its realm ports and locale.
    browser_client_dir: Path | None = None
    browser_chromium: Path | None = None
    browser_locale: str = "deDE"
    browser_auth_port: int = 3724
    browser_world_port: int = 8085
    browser_lanes: tuple = ()   # FR-16.21: ((vault slot, character), ...) for lanes 2, 3, ...
    fixtures: str = "docker"    # FR-10.21: Go fixtures in the pinned golang container, or "host"


def load_config(path: Path) -> Config:
    """Reads forge.toml; keys of the removed real-client backends (wine_prefix, window_name,
    report_timeout, wowcontrol_*) are ignored, so older files still load."""
    with path.expanduser().resolve().open("rb") as fh:
        obj = tomllib.load(fh)
    client = obj.get("client", {})
    realm = obj.get("realm", {})
    release = obj.get("release", {})
    browser = obj.get("browser", {})
    wow = client.get("wow_dir")
    if not wow:
        raise ValueError("Set [client] wow_dir in forge.toml")
    realm_path = realm.get("source_dir")
    backend = client.get("automation_backend", "browser")
    if backend != "browser":
        raise ValueError(f'automation_backend "{backend}" was removed on 2026-12-01: live runs use the browser '
                         'backend only. Set automation_backend = "browser" or leave it out (forge browser setup)')
    fixtures = realm.get("fixtures", "docker")
    if fixtures not in ("docker", "host"):
        raise ValueError('[realm] fixtures must be "docker" (no Go on the PC) or "host"')
    locale = browser.get("locale", "deDE")
    if locale not in ("deDE", "enGB"):
        raise ValueError("[browser] locale must be deDE or enGB (the locales wotlk-client runs)")
    return Config(
        wow_dir=Path(wow).expanduser().resolve(),
        realm_dir=Path(realm_path).expanduser().resolve() if realm_path else None,
        automation_backend=backend,
        release_addons_repo=Path(release["addons_repo"]).expanduser().resolve() if release.get("addons_repo") else None,
        release_website_repo=Path(release["website_repo"]).expanduser().resolve() if release.get("website_repo") else None,
        browser_client_dir=Path(browser["client_dir"]).expanduser().resolve() if browser.get("client_dir") else None,
        browser_chromium=Path(browser["chromium"]).expanduser().resolve() if browser.get("chromium") else None,
        browser_locale=locale,
        browser_auth_port=int(browser.get("auth_port", 3724)),
        browser_world_port=int(browser.get("world_port", 8085)),
        browser_lanes=_lanes(browser.get("lanes", [])),
        fixtures=fixtures,
    )


def _lanes(entries) -> tuple:
    """`[browser] lanes = ["lane2:Character", ...]` (FR-16.21): each a vault slot and its one character."""
    import re
    from .vault import LANE_SLOTS
    if not isinstance(entries, list):
        raise ValueError('[browser] lanes must be a list such as ["lane2:Zweitest"]')
    out = []
    for entry in entries:
        slot, _, character = str(entry).partition(":")
        if slot not in LANE_SLOTS or not re.fullmatch(r"[A-Za-z]{2,12}", character):
            raise ValueError(f'[browser] lanes entries are "slot:Character" with slot one of {LANE_SLOTS}, not {entry!r}')
        out.append((slot, character))
    if len({slot for slot, _ in out}) != len(out):
        raise ValueError("[browser] lanes must use each slot once")
    return tuple(out)
