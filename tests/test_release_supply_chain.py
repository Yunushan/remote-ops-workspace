import importlib.util
import io
import json
import sys
import tarfile
import zipfile
from pathlib import Path
from types import SimpleNamespace


def load_make_release():
    path = Path("scripts/make_release.py")
    spec = importlib.util.spec_from_file_location("make_release", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load make_release.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["make_release"] = module
    spec.loader.exec_module(module)
    return module


def test_release_version_validation_rejects_non_release_versions() -> None:
    make_release = load_make_release()
    make_release.validate_version("1.2.3")
    make_release.validate_version("1.2.3rc1")
    for version in ["1.2", "1.2.3+local", "v1.2.3", "1.2.3.dev1"]:
        try:
            make_release.validate_version(version)
        except SystemExit:
            pass
        else:
            raise AssertionError(f"release version should be rejected: {version}")


def test_standalone_web_release_includes_demo_policy(tmp_path: Path) -> None:
    make_release = load_make_release()
    target = next(target for target in make_release.TARGETS if target.web_only)
    make_release.build_target(target, "1.2.3", tmp_path)

    archive_root = "remote-ops-workspace-v1.2.3-web-pwa"
    with zipfile.ZipFile(tmp_path / f"{archive_root}.zip") as archive:
        policy = json.loads(archive.read(f"{archive_root}/enterprise-policy.json"))

    assert policy == {
        "active": False,
        "allow_user_profiles": True,
        "has_restricted_locks": False,
        "locked_settings": [],
    }


def test_release_source_excludes_connection_profile_examples() -> None:
    make_release = load_make_release()
    entries = list(make_release.iter_project_paths(make_release.PROJECT_FILES, web_only=False))
    relatives = {relative for _, relative in entries}

    assert "configs/profiles.example.json" not in relatives
    assert "configs/release_matrix.json" in relatives


def test_release_tag_guard_allows_manual_controller_branch(monkeypatch) -> None:
    make_release = load_make_release()
    monkeypatch.setenv("RELEASE_TAG", "v1.2.3")
    monkeypatch.setenv("GITHUB_REF_NAME", "main")
    monkeypatch.setenv("GITHUB_REF_TYPE", "branch")

    make_release.validate_github_tag("1.2.3")


def test_release_tag_guard_rejects_wrong_dispatch_tag(monkeypatch) -> None:
    make_release = load_make_release()
    monkeypatch.setenv("RELEASE_TAG", "v1.2.4")
    monkeypatch.setenv("GITHUB_REF_NAME", "main")
    monkeypatch.setenv("GITHUB_REF_TYPE", "branch")

    try:
        make_release.validate_github_tag("1.2.3")
    except SystemExit as exc:
        assert "RELEASE_TAG='v1.2.4'" in str(exc)
    else:
        raise AssertionError("mismatched workflow-dispatch release tag should be rejected")


def test_release_dist_must_be_inside_repo(tmp_path: Path) -> None:
    make_release = load_make_release()
    try:
        make_release.resolve_dist(make_release.ROOT)
    except SystemExit as exc:
        assert "repository root" in str(exc)
    else:
        raise AssertionError("release dist must not be repository root")

    # pytest's basetemp may be configured inside the checkout. Walk upward
    # before constructing the negative-case path so this test still proves
    # the repository-boundary guard under that configuration.
    repository_root = make_release.ROOT.resolve()
    outside_root = tmp_path.resolve()
    while outside_root == repository_root or repository_root in outside_root.parents:
        outside_root = outside_root.parent
    outside_dist = outside_root / "release-dist-outside-test"

    try:
        make_release.resolve_dist(outside_dist)
    except SystemExit as exc:
        assert "inside the repository" in str(exc)
    else:
        raise AssertionError("release dist outside repo should be rejected")

    assert make_release.resolve_dist(make_release.ROOT / "dist-test") == (make_release.ROOT / "dist-test").resolve()


def test_release_bundles_exclude_connection_profile_examples() -> None:
    make_release = load_make_release()

    entries = {
        relative
        for _path, relative in make_release.iter_project_paths(make_release.PROJECT_FILES, web_only=False)
    }

    assert "configs/profiles.example.json" not in entries
    assert "configs/release_matrix.json" in entries


def test_file_integrity_reports_size_and_sha256(tmp_path: Path) -> None:
    make_release = load_make_release()
    artifact = tmp_path / "artifact.txt"
    artifact.write_bytes(b"release\n")
    integrity = make_release.file_integrity(artifact)
    assert integrity["size_bytes"] == len("release\n")
    assert integrity["sha256"] == make_release.sha256_file(artifact)
    assert len(integrity["sha256"]) == 64


def test_manifest_and_checksum_file_include_artifact_integrity(tmp_path: Path) -> None:
    make_release = load_make_release()
    old_root = make_release.ROOT
    make_release.ROOT = tmp_path
    try:
        dist = tmp_path / "dist"
        dist.mkdir()
        asset = dist / "asset.txt"
        asset.write_text("payload", encoding="utf-8")
        artifacts = [
            make_release.artifact_record(
                phase="test",
                target="asset",
                label="Asset",
                path=asset,
                format="txt",
                install_command="cat asset.txt",
                notes=[],
            )
        ]
        manifest_rel = make_release.write_manifest("1.2.3", artifacts, dist)
        checksum_rel = make_release.write_checksums("1.2.3", artifacts, tmp_path / manifest_rel, dist)
        manifest = json.loads((tmp_path / manifest_rel).read_text(encoding="utf-8"))
        checksums = (tmp_path / checksum_rel).read_text(encoding="utf-8")
    finally:
        make_release.ROOT = old_root

    assert manifest["schema_version"] == 1
    assert manifest["toolchain"]["python"]["constraints_file"] == "requirements-release.txt"
    assert manifest["artifacts"][0]["size_bytes"] == 7
    assert len(manifest["artifacts"][0]["sha256"]) == 64
    assert "asset.txt" in checksums
    assert "release-manifest.json" in checksums


def test_release_manifest_uses_canonical_asset_paths_for_custom_dist(tmp_path: Path) -> None:
    make_release = load_make_release()
    old_root = make_release.ROOT
    make_release.ROOT = tmp_path
    try:
        dist = tmp_path / "dist" / "release-smoke"
        dist.mkdir(parents=True)
        asset = dist / "asset.txt"
        asset.write_text("payload", encoding="utf-8")
        artifact = make_release.artifact_record(
            phase="test",
            target="asset",
            label="Asset",
            path=asset,
            format="txt",
            install_command="cat asset.txt",
            notes=[],
        )
        manifest_rel = make_release.write_manifest("1.2.3", [artifact], dist)
        checksum_rel = make_release.write_checksums("1.2.3", [artifact], tmp_path / manifest_rel, dist)
    finally:
        make_release.ROOT = old_root

    manifest = json.loads((tmp_path / manifest_rel).read_text(encoding="utf-8"))
    checksums = (tmp_path / checksum_rel).read_text(encoding="utf-8")
    assert manifest["artifacts"][0]["file"] == "dist/asset.txt"
    assert checksums == f"{make_release.sha256_file(asset)}  asset.txt\n{make_release.sha256_file(tmp_path / manifest_rel)}  remote-ops-workspace-v1.2.3-release-manifest.json\n"


def test_python_package_build_receives_source_date_epoch(monkeypatch, tmp_path: Path) -> None:
    make_release = load_make_release()
    old_root = make_release.ROOT
    make_release.ROOT = tmp_path
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1704067200")

    def fake_run(command, *, cwd, env, check) -> None:
        assert command[:4] == [make_release.sys.executable, "-m", "build", "--no-isolation"]
        assert command[-1] == str(tmp_path)
        assert cwd == tmp_path.parent
        assert check is True
        assert env["SOURCE_DATE_EPOCH"] == "1704067200"
        outdir = Path(command[command.index("--outdir") + 1])
        (outdir / "remote_ops_workspace-1.2.3-py3-none-any.whl").write_bytes(b"wheel")
        _write_sdist(
            outdir / "remote_ops_workspace-1.2.3.tar.gz",
            ["remote_ops_workspace-1.2.3/PKG-INFO"],
            mtime=1_700_000_000,
        )

    monkeypatch.setattr(make_release.subprocess, "run", fake_run)
    try:
        dist = tmp_path / "dist"
        dist.mkdir()
        artifacts = make_release.build_python_package("1.2.3", dist)
    finally:
        make_release.ROOT = old_root

    assert [artifact["file"] for artifact in artifacts] == [
        "dist/remote_ops_workspace-1.2.3-py3-none-any.whl",
        "dist/remote_ops_workspace-1.2.3.tar.gz",
    ]


def test_python_sdist_normalization_is_deterministic(tmp_path: Path) -> None:
    make_release = load_make_release()
    sdist = tmp_path / "remote_ops_workspace-1.2.3.tar.gz"

    _write_sdist(sdist, ["package/b.txt", "package/a.txt"], mtime=1_700_000_000)
    make_release.normalize_python_sdist(sdist)
    first = sdist.read_bytes()

    _write_sdist(sdist, ["package/a.txt", "package/b.txt"], mtime=1_710_000_000)
    make_release.normalize_python_sdist(sdist)
    second = sdist.read_bytes()

    assert first == second
    with tarfile.open(sdist, "r:gz") as archive:
        assert archive.getnames() == ["package/a.txt", "package/b.txt"]
        assert all(member.mtime == make_release.DEFAULT_SOURCE_DATE_EPOCH for member in archive)
        assert all(member.uid == 0 and member.gid == 0 for member in archive)


def test_python_sdist_normalization_retries_transient_windows_rename(monkeypatch, tmp_path: Path) -> None:
    make_release = load_make_release()
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    sdist = tmp_path / "candidate.tar.gz"
    _write_sdist(sdist, ["package/PKG-INFO"], mtime=1_700_000_000)
    original = sdist.read_bytes()
    replace = make_release.os.replace
    attempts = []

    def transient_replace(staged, destination):
        attempts.append(Path(destination))
        if len(attempts) == 1:
            assert sdist.read_bytes() == original
            error = PermissionError("transient Windows rename denial")
            error.winerror = 5
            raise error
        replace(staged, destination)

    monkeypatch.setattr(make_release.os, "replace", transient_replace)
    make_release.normalize_python_sdist(sdist)
    assert attempts == [sdist, sdist]
    with tarfile.open(sdist, "r:gz") as archive:
        assert archive.getmember("package/PKG-INFO").mtime == make_release.DEFAULT_SOURCE_DATE_EPOCH


def _write_sdist(path: Path, names: list[str], *, mtime: int) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name in names:
            payload = name.encode("utf-8")
            member = tarfile.TarInfo(name)
            member.size = len(payload)
            member.mtime = mtime
            member.uid = 123
            member.gid = 456
            member.uname = "builder"
            member.gname = "builders"
            archive.addfile(member, io.BytesIO(payload))


def test_source_python_release_environment_sbom_is_deterministic(
    monkeypatch, tmp_path: Path
) -> None:
    make_release = load_make_release()
    monkeypatch.setattr(
        make_release.importlib.metadata,
        "distributions",
        lambda: [
            SimpleNamespace(metadata={"Name": "Example_Dep"}, version="1.2.3"),
            SimpleNamespace(metadata={"Name": "Another.Package"}, version="4.5.6"),
        ],
    )
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1704067200")
    old_root = make_release.ROOT
    make_release.ROOT = tmp_path
    try:
        dist = tmp_path / "dist"
        dist.mkdir()
        artifact = make_release.build_release_environment_sbom("1.2.3", dist)
        first = (dist / "remote-ops-workspace-v1.2.3-sbom.cdx.json").read_text(encoding="utf-8")
        make_release.build_release_environment_sbom("1.2.3", dist)
        second = (dist / "remote-ops-workspace-v1.2.3-sbom.cdx.json").read_text(encoding="utf-8")
    finally:
        make_release.ROOT = old_root

    payload = json.loads(first)
    assert first == second
    assert artifact["file"] == "dist/remote-ops-workspace-v1.2.3-sbom.cdx.json"
    assert artifact["format"] == "cyclonedx-json"
    assert payload["bomFormat"] == "CycloneDX"
    assert payload["specVersion"] == "1.5"
    assert payload["metadata"]["timestamp"] == "2024-01-01T00:00:00Z"
    assert payload["components"] == [
        {
            "bom-ref": "pkg:pypi/another-package@4.5.6",
            "name": "Another.Package",
            "purl": "pkg:pypi/another-package@4.5.6",
            "type": "library",
            "version": "4.5.6",
        },
        {
            "bom-ref": "pkg:pypi/example-dep@1.2.3",
            "name": "Example_Dep",
            "purl": "pkg:pypi/example-dep@1.2.3",
            "type": "library",
            "version": "1.2.3",
        },
    ]


def test_release_archive_metadata_is_deterministic(tmp_path: Path) -> None:
    make_release = load_make_release()
    zip_path = tmp_path / "asset.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        make_release.add_text_to_zip(archive, "asset.txt", "payload")
    with zipfile.ZipFile(zip_path) as archive:
        info = archive.getinfo("asset.txt")
        assert info.date_time == make_release.zip_datetime()
        assert (info.external_attr >> 16) == 0o644

    tar_path = tmp_path / "asset.tar"
    with tarfile.open(tar_path, "w") as archive:
        make_release.add_text_to_tar(archive, "asset.txt", "payload")
    with tarfile.open(tar_path) as archive:
        info = archive.getmember("asset.txt")
        assert info.mtime == make_release.source_date_epoch()
        assert info.uid == 0
        assert info.gid == 0
        assert info.mode == 0o644


def test_release_workflow_uses_minimal_permissions() -> None:
    candidate = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    promotion = Path(".github/workflows/release-promotion.yml").read_text(encoding="utf-8")
    assert "permissions:\n  contents: read" in candidate
    assert "persist-credentials: false" in candidate
    assert "      contents: write" in promotion
    assert "Upload every certified asset to the new numeric draft" in promotion
    assert promotion.count("tag_name: $tag") == 1


def test_release_workflow_uses_pinned_toolchain() -> None:
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    assert 'SOURCE_DATE_EPOCH: "1704067200"' in workflow
    assert "--require-hashes" in workflow
    assert "requirements-locks/windows-arm64-bootstrap.txt" in workflow
    assert 'python -m pip install --no-deps --no-build-isolation' in workflow
    assert "python -m pip install --upgrade" not in workflow
    assert "choco install innosetup --version=6.7.1" in workflow
    assert "dotnet tool install --global wix --version 5.0.2" in workflow


def test_native_manifest_scripts_add_integrity_fields() -> None:
    linux = Path("scripts/make_linux_native.sh").read_text(encoding="utf-8")
    macos = Path("scripts/make_macos_native.sh").read_text(encoding="utf-8")
    windows = Path("scripts/make_windows_native.ps1").read_text(encoding="utf-8")
    assert "sha256_file" in linux
    assert "size_bytes" in linux
    assert "sha256_file" in macos
    assert "size_bytes" in macos
    assert "Get-FileHash -Algorithm SHA256" in windows
    assert "size_bytes" in windows


def test_native_release_scripts_emit_checksum_sidecars() -> None:
    linux = Path("scripts/make_linux_native.sh").read_text(encoding="utf-8")
    macos = Path("scripts/make_macos_native.sh").read_text(encoding="utf-8")
    windows = Path("scripts/make_windows_native.ps1").read_text(encoding="utf-8")
    assert "linux-{appimage_arch}-native-SHA256SUMS.txt" in linux
    assert "macos-{arch}-native-SHA256SUMS.txt" in macos
    assert "windows-$Arch-native-SHA256SUMS.txt" in windows
    assert "write_checksums([deb, rpm, appimage, tarball, manifest_path], checksums)" in linux
    assert "write_checksums([dmg, pkg, manifest_path], checksums)" in macos
    assert "Write-NativeChecksums" in windows


def test_linux_appimagetool_is_versioned_and_requires_reviewed_sha256() -> None:
    linux = Path("scripts/make_linux_native.sh").read_text(encoding="utf-8")
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    toolchain = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    appimagetool = next(
        row for row in toolchain["native_toolchains"]["linux"] if row["name"] == "appimagetool"
    )
    expected_sha256 = {
        "x86_64": "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0",
        "aarch64": "f0837e7448a0c1e4e650a93bb3e85802546e60654ef287576f46c71c126a9158",
        "i686": "7ad9ff47c203aae0149b18f6df9e3018b2e2f470ea644a0413e3ded39e9e3bdb",
        "armhf": "42b61cba5495d8aaf418a5c9a015a49b85ad92efabcbd3c341f1540440e4e23d",
    }

    assert appimagetool["version"] == "1.9.1"
    assert appimagetool["sha256"] == expected_sha256
    assert appimagetool["embedded_runtime"]["version"] == "20251108"
    assert appimagetool["embedded_runtime"]["sha256"] == {
        "x86_64": "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d",
        "aarch64": "00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444",
        "i686": "e72ea0b140a0a16e680713238a6f30aad278b62c4ca17919c554864124515498",
        "armhf": "e9060d37577b8a29914ec12d8740add24e19ff29012fb1fa0f60daf62db0688d",
    }
    assert "releases/download/${APPIMAGETOOL_VERSION}/" in linux
    assert "/continuous/" not in linux
    assert 'if [[ "$APPIMAGETOOL_SHA256" != "$EXPECTED_APPIMAGETOOL_SHA256" ]]' in linux
    assert 'echo "${EXPECTED_APPIMAGETOOL_SHA256}  ${APPIMAGETOOL}" | sha256sum -c -' in linux
    assert "command -v appimagetool" not in linux
    assert 'APPIMAGETOOL_VERSION: "1.9.1"' in workflow
    assert "APPIMAGETOOL_SHA256: ${{ matrix.appimagetool_sha256 }}" in workflow
    assert '--runtime-file "$APPIMAGE_RUNTIME"' in linux
    assert 'APPIMAGE_RUNTIME_VERSION: "20251108"' in workflow
    assert "APPIMAGE_RUNTIME_SHA256: ${{ matrix.appimage_runtime_sha256 }}" in workflow


def test_linux_native_build_allows_branch_evidence_dispatch_with_release_tag_binding() -> None:
    linux = Path("scripts/make_linux_native.sh").read_text(encoding="utf-8")
    workflow = Path(".github/workflows/extended-platform-evidence.yml").read_text(encoding="utf-8")

    assert 'EXPECTED_TAG="v${VERSION}"' in linux
    assert 'RELEASE_TAG=\'${RELEASE_TAG}\'' in linux
    assert '"${GITHUB_REF_TYPE:-}" == "tag"' in linux
    assert '"${GITHUB_REF_NAME}" == v*' in linux
    assert "RELEASE_TAG: ${{ inputs.release_tag }}" in workflow


def test_windows_and_macos_builds_allow_manual_controller_branch_with_release_tag_binding() -> None:
    macos = Path("scripts/make_macos_native.sh").read_text(encoding="utf-8")
    windows = Path("scripts/make_windows_native.ps1").read_text(encoding="utf-8")

    assert "${RELEASE_TAG:-}" in macos
    assert "${GITHUB_REF_TYPE:-}" in macos
    assert '"${GITHUB_REF_NAME}" == v*' in macos
    assert "$env:RELEASE_TAG" in windows
    assert "$env:GITHUB_REF_TYPE" in windows
    assert '.StartsWith("v")' in windows
