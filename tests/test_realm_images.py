"""FR-11.14: the CI builds the realm images at the NFR-1.12 pins and publishes them on ghcr.io."""
import json

import pytest

from addon_forge import local_realm, realm_images


def test_tag_and_names_follow_the_pins():
    tag = realm_images.tag()
    assert tag == f"ac-{local_realm.AZEROTHCORE_COMMIT[:12]}-ale-{local_realm.MOD_ALE_COMMIT[:12]}"
    assert realm_images.TARGETS == ("worldserver", "authserver", "db-import", "client-data")
    assert realm_images.reference("worldserver") == f"ghcr.io/robinschweitz/forge-realm-worldserver:{tag}"
    with pytest.raises(ValueError):
        realm_images.reference("tools")


def test_each_target_is_built_from_the_patched_checkout_with_lua51_and_source_labels(tmp_path):
    commands = realm_images.build_commands(tmp_path, push=True, metadata=tmp_path / "meta")
    assert [c[c.index("--target") + 1] for c in commands] == list(realm_images.TARGETS)
    for command, target in zip(commands, realm_images.TARGETS):
        assert command[:3] == ["docker", "buildx", "build"]
        assert f"CMAKE_EXTRA_OPTIONS={local_realm.LUA51_OPTION}" in command
        assert command[command.index("--file") + 1] == str(tmp_path / "apps" / "docker" / "Dockerfile")
        assert command[-1] == str(tmp_path)
        assert "--push" in command and "--load" not in command
        assert command[command.index("--tag") + 1] == realm_images.reference(target)
        labels = [command[i + 1] for i, a in enumerate(command) if a == "--label"]
        assert "org.opencontainers.image.source=https://github.com/robinschweitz/addon-forge" in labels
        assert f"org.addon-forge.azerothcore={realm_images.AZEROTHCORE_SOURCE}@{local_realm.AZEROTHCORE_COMMIT}" in labels
        assert f"org.addon-forge.mod-ale={local_realm.MOD_ALE_REPO}@{local_realm.MOD_ALE_COMMIT}" in labels
        assert command[command.index("--metadata-file") + 1] == str(tmp_path / "meta" / f"{target}.json")
    local = realm_images.build_commands(tmp_path, push=False, metadata=tmp_path / "meta")
    assert all("--load" in c and "--push" not in c for c in local)


def test_prepare_fetches_both_pins_and_patches_the_dockerfile(tmp_path, monkeypatch):
    done = []
    monkeypatch.setattr(local_realm, "_fetch_pinned", lambda path, url, commit: done.append((url, commit)) or
                        path.mkdir(parents=True))
    monkeypatch.setattr(local_realm, "patch_dockerfile", lambda realm: done.append(("patch", realm)))
    realm = tmp_path / "realm"
    realm_images.prepare(realm)
    assert done == [(local_realm.OFFICIAL_REPO, local_realm.AZEROTHCORE_COMMIT),
                    (local_realm.MOD_ALE_REPO, local_realm.MOD_ALE_COMMIT), ("patch", realm)]
    with pytest.raises(RuntimeError, match="empty"):
        realm_images.prepare(realm)     # never builds over an existing folder


def test_a_published_tag_is_skipped_and_digests_are_reported(tmp_path, monkeypatch):
    ran = []

    def run(argv, **_):
        ran.append(argv)

        class Done:
            returncode = 0 if "imagetools" in argv and "worldserver" in argv[-1] else 1
        if argv[:3] == ["docker", "buildx", "build"]:
            meta = argv[argv.index("--metadata-file") + 1]
            target = argv[argv.index("--target") + 1]
            open(meta, "w").write(json.dumps({"containerimage.digest": "sha256:" + target[0] * 64}))
            Done.returncode = 0
        return Done
    monkeypatch.setattr(realm_images, "prepare", lambda realm: realm.mkdir(parents=True))
    result = realm_images.build(tmp_path / "realm", push=True, run=run)
    built = [a[a.index("--target") + 1] for a in ran if a[:3] == ["docker", "buildx", "build"]]
    assert built == ["authserver", "db-import", "client-data"], "the published worldserver tag is not rebuilt"
    assert result["skipped"] == [realm_images.reference("worldserver")]
    assert result["digests"][realm_images.reference("authserver")] == "sha256:" + "a" * 64
    assert set(result["digests"]) == {realm_images.reference(t) for t in built}


def test_a_failed_build_stops_and_names_the_target(tmp_path, monkeypatch):
    def run(argv, **_):
        class Done:
            returncode = 1
        return Done
    monkeypatch.setattr(realm_images, "prepare", lambda realm: realm.mkdir(parents=True))
    with pytest.raises(RuntimeError, match="worldserver"):
        realm_images.build(tmp_path / "realm", push=False, run=run)


def test_the_workflow_runs_only_on_main_with_package_rights_and_pinned_actions():
    from pathlib import Path
    text = (Path(__file__).parents[1] / ".github" / "workflows" / "realm-images.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch" in text and "branches: [main]" in text and "pull_request" not in text
    assert "packages: write" in text and "permissions: {}" in text
    uses = [line.split("uses:")[1].strip() for line in text.splitlines() if "uses:" in line]
    assert uses and all("@" in u and len(u.split("@")[1].split()[0]) == 40 for u in uses), "actions pinned by commit"
    assert "--push" in text and "realm_images" in text


def test_the_recorded_digests_belong_to_the_pins():
    """FR-11.14: setup pulls by the digests in local_realm; a new pin needs new digests from the CI."""
    from addon_forge import local_realm
    assert local_realm.REALM_IMAGE_TAG == realm_images.tag(), "pins changed: record the CI's new digests"
    assert set(local_realm.REALM_IMAGE_DIGESTS) == set(realm_images.TARGETS)
    assert set(local_realm.REALM_SERVICES.values()) == set(realm_images.TARGETS)
    assert all(d.startswith("sha256:") and len(d) == 71 for d in local_realm.REALM_IMAGE_DIGESTS.values())
    assert realm_images.REGISTRY == local_realm.REALM_IMAGE_REGISTRY
