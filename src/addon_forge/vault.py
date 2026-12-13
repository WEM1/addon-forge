"""The marked test copy and the test accounts' credentials in the OS vault: Windows Credential
Manager, or on Linux the desktop's Secret Service or KWallet (FR-17.9; plaintext keyrings refused).

The browser backend reads the client files of the marked test copy (FR-16.13) and
logs in with these credentials (FR-16.4); a password is never typed, logged or put
on a command line (SECURITY.md SC-011).
"""
from __future__ import annotations

import getpass
import hashlib
from pathlib import Path
import re
import sys

TEST_MARKER = ".addon-forge-test-copy.json"
LANE_SLOTS = tuple(f"lane{k}" for k in range(2, 41))   # FR-16.21, FR-16.22: lanes 2-40
MEMBER_LANE_SLOTS = tuple(f"lane{k}m" for k in range(2, 41))   # #170: each lane's second player
SLOTS = ("main", "member", *LANE_SLOTS, *MEMBER_LANE_SLOTS)


def _client_binary(wow_dir: Path) -> Path:
    for basename in ("Wow.exe", "WoW.exe"):
        path = wow_dir / basename
        if path.is_file():
            return path
    raise FileNotFoundError(f"WoW client executable absent from {wow_dir}")


def _test_copy(wow_dir: Path) -> Path:
    """The marked, isolated test copy of the client (SC-006); anything else is refused."""
    wow = wow_dir.expanduser().resolve()
    marker = wow / TEST_MARKER
    if not marker.is_file() or marker.is_symlink():
        raise RuntimeError(
            "Test accounts belong to a marked, isolated Forge test WoW copy; "
            "they are never stored for an unmarked installation."
        )
    _client_binary(wow)
    return wow


def _vault_service(wow_dir: Path, slot: str = "main") -> str:
    import os
    if slot not in SLOTS:
        raise ValueError(f"Credential slot must be one of {SLOTS}")
    # Case-insensitive Windows path: secrets scoped only to this test copy. "main" keeps
    # the original service name; the second player ("member") gets its own entry.
    path = os.path.normcase(str(wow_dir.resolve()))
    service = "AddonForge-WoW-Test-" + hashlib.sha256(path.encode("utf-8")).hexdigest()[:24]
    return service if slot == "main" else service + "-" + slot


# Encrypted OS vaults only (SC-011): Windows Credential Manager, and on Linux the desktop's
# Secret Service (GNOME Keyring, KWallet through ksecretd) or KWallet directly.
VAULT_BACKENDS = {"win32": ("keyring.backends.Windows",),
                  "linux": ("keyring.backends.SecretService", "keyring.backends.kwallet")}


def _vault():
    allowed = VAULT_BACKENDS.get(sys.platform)
    if not allowed:
        raise RuntimeError("The test-account vault needs Windows Credential Manager or a Linux desktop vault "
                           "(Secret Service, KWallet).")
    try:
        import keyring
    except ImportError as exc:
        hint = (r'.\.venv\Scripts\python.exe -m pip install -e ".[windows]"' if sys.platform == "win32"
                else "'.venv/bin/pip install -e \".[linux]\"'")
        raise RuntimeError("Credential vault support missing; run " + hint) from exc
    backend = keyring.get_keyring()
    if not type(backend).__module__.startswith(allowed):
        raise RuntimeError("Expected an encrypted OS keyring backend (" + ", ".join(allowed) + "); "
                           "refusing to store credentials in a fallback/plaintext backend.")
    return keyring


def save_credentials(wow_dir: Path, account: str, *, read_password=None, slot: str = "main") -> None:
    wow = _test_copy(wow_dir)
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{2,15}", account):
        raise ValueError("Use a 3-16 character ASCII test account name.")
    keyring = _vault()
    password = (read_password or getpass.getpass)("Local test account password (hidden): ")
    try:
        if not password or len(password) > 16 or not password.isascii() or not password.isprintable():
            raise ValueError("WoW test-account password must be 1-16 printable ASCII characters.")
        service = _vault_service(wow, slot)
        keyring.set_password(service, "account", account.upper())
        keyring.set_password(service, "password", password)
    finally:
        password = ""
    print("Saved test-account credentials in the OS credential vault. "
          "Nothing was written to forge.local.toml or the shell history.")


def _credentials(wow_dir: Path, slot: str = "main") -> tuple[str, str]:
    keyring = _vault()
    service = _vault_service(wow_dir, slot)
    account = keyring.get_password(service, "account")
    password = keyring.get_password(service, "password")
    if not account or not password:
        raise RuntimeError("No stored local test account. Run 'forge ... client login save --account FORGETEST'"
                           + (f" --slot {slot}" if slot != "main" else "") + ".")
    return account, password
