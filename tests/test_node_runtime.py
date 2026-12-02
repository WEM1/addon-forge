"""Forge's own Node on Linux (REQUIREMENTS.md FR-17.9): pinned, hash-checked, no sudo."""
import hashlib
import io
import subprocess
import tarfile

import pytest

from addon_forge import node_runtime


def tarball(entries) -> bytes:
    """An .tar.xz with (name, kind, data-or-linkname) entries."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:xz") as tar:
        for name, kind, value in entries:
            info = tarfile.TarInfo(name)
            info.mode = 0o755   # like the real tarball: folders must be enterable, bin/node runnable
            if kind == "dir":
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            elif kind == "sym":
                info.type, info.linkname = tarfile.SYMTYPE, value
                tar.addfile(info)
            elif kind == "hard":
                info.type, info.linkname = tarfile.LNKTYPE, value
                tar.addfile(info)
            else:
                info.size = len(value)
                tar.addfile(info, io.BytesIO(value))
    return out.getvalue()


TOP = f"node-v{node_runtime.NODE_VERSION}-linux-x64"
GOOD = [(TOP, "dir", None), (f"{TOP}/bin", "dir", None), (f"{TOP}/bin/node", "file", b"#!node")]


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(node_runtime.sys, "platform", "linux")
    monkeypatch.setattr(node_runtime.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(node_runtime.platform, "libc_ver", lambda: ("glibc", "2.39"))


def runs(version="v22.23.5", code=0):
    return lambda argv, **kw: subprocess.CompletedProcess(argv, code, stdout=version + "\n", stderr="")


def pin(monkeypatch, data: bytes):
    monkeypatch.setitem(node_runtime.NODE_SHA256, "linux-x64", hashlib.sha256(data).hexdigest())


def test_the_pinned_build_is_installed_after_its_hash_matches(tmp_path, linux, monkeypatch):
    data = tarball(GOOD)
    pin(monkeypatch, data)
    urls = []
    root = tmp_path / "node"
    folder = node_runtime.install(root=root, download=lambda url: urls.append(url) or data, run=runs())
    assert urls == [f"https://nodejs.org/dist/v{node_runtime.NODE_VERSION}/{TOP}.tar.xz"]
    assert folder == root / "bin" and (folder / "node").read_bytes() == b"#!node"
    assert node_runtime.node_command(root) == str(folder / "node")
    env = node_runtime.with_path({"PATH": "/usr/bin"}, root)
    assert env["PATH"].startswith(str(folder))


def test_a_wrong_hash_is_refused_and_nothing_is_installed(tmp_path, linux):
    root = tmp_path / "node"
    with pytest.raises(RuntimeError, match="SHA-256"):
        node_runtime.install(root=root, download=lambda url: tarball(GOOD), run=runs())
    assert not root.exists()
    assert node_runtime.node_command(root) == "node"


@pytest.mark.parametrize("bad", [
    ("../evil", "file", b"x"),
    (f"{TOP}/bin/npm", "sym", "/usr/bin/sh"),
    (f"{TOP}/bin/npm", "sym", "../../../outside"),
    (f"{TOP}/bin/hard", "hard", f"{TOP}/bin/node"),
])
def test_an_archive_that_leaves_its_folder_is_refused(tmp_path, linux, monkeypatch, bad):
    data = tarball(GOOD + [bad])
    pin(monkeypatch, data)
    with pytest.raises(RuntimeError, match="refusing the archive"):
        node_runtime.install(root=tmp_path / "node", download=lambda url: data, run=runs())
    assert not (tmp_path / "node").exists() and not (tmp_path / "evil").exists()


def test_a_build_that_does_not_run_here_is_removed(tmp_path, linux, monkeypatch):
    data = tarball(GOOD)
    pin(monkeypatch, data)
    with pytest.raises(RuntimeError, match="yourself"):
        node_runtime.install(root=tmp_path / "node", download=lambda url: data, run=runs(code=127))
    assert not (tmp_path / "node").exists()


def test_musl_and_other_systems_are_told_to_install_node_themselves(tmp_path, monkeypatch):
    fetch = lambda url: pytest.fail("downloaded")  # noqa: E731
    monkeypatch.setattr(node_runtime.sys, "platform", "linux")
    monkeypatch.setattr(node_runtime.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(node_runtime.platform, "libc_ver", lambda: ("", ""))
    with pytest.raises(RuntimeError, match="glibc"):
        node_runtime.install(root=tmp_path / "node", download=fetch)
    monkeypatch.setattr(node_runtime.sys, "platform", "darwin")
    with pytest.raises(RuntimeError, match="yourself"):
        node_runtime.install(root=tmp_path / "node", download=fetch)


def test_browser_setup_installs_node_on_linux_only_when_allowed(tmp_path, monkeypatch, linux):
    from addon_forge import browser_setup
    from addon_forge.config import Config
    (tmp_path / "c" / ".git").mkdir(parents=True)
    cfg = Config(wow_dir=tmp_path / "wow", browser_client_dir=tmp_path / "c")
    monkeypatch.setattr(browser_setup.sys, "platform", "linux")
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        if argv[-1] == "--version":
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="")   # no Node
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
    installed = []
    with pytest.raises(RuntimeError, match="--install-prereqs"):
        browser_setup.setup(cfg, approve=True, run=run, install_node=lambda: installed.append(1))
    assert not installed
    with pytest.raises(RuntimeError, match="source_dir"):   # stops later, at the realm tables
        browser_setup.setup(cfg, approve=True, install_prereqs=True, run=run,
                            install_node=lambda: installed.append(1))
    assert installed == [1]
    assert not any(argv[0] == "winget" for argv in calls)


@pytest.mark.skipif(not hasattr(__import__("os"), "getuid"), reason="symlinks need POSIX")
def test_links_inside_the_folder_are_kept(tmp_path, linux, monkeypatch):
    """The real tarball links bin/npm to ../lib/node_modules/npm/bin/npm-cli.js."""
    data = tarball(GOOD + [(f"{TOP}/lib", "dir", None), (f"{TOP}/lib/npm-cli.js", "file", b"npm"),
                           (f"{TOP}/bin/npm", "sym", "../lib/npm-cli.js")])
    pin(monkeypatch, data)
    folder = node_runtime.install(root=tmp_path / "node", download=lambda url: data, run=runs())
    assert (folder / "npm").is_symlink() and (folder / "npm").read_bytes() == b"npm"
