from __future__ import annotations

import copy
import importlib.util
import json
import os
import plistlib
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
TARGETS = ("macos-x64", "macos-arm64", "linux-x86_64", "linux-aarch64")
BASH = shutil.which("bash") if os.name != "nt" else None


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def helpers(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import candidate_native_proof as proof
    import candidate_posix_byte_binding as binding

    # Fixtures exercise binding; no fake CArchive is accepted by production init.
    # Native runner validation of actual PyInstaller inspection remains pending.
    monkeypatch.setattr(
        proof,
        "archive_inventory",
        lambda path: {"artifact_sha256": binding.digest(path), "toc": ["fixture"]},
    )
    return binding, proof


CANARY = r"""#!/usr/bin/env bash
printf 'fixture-probe\n' >> "$NATIVE_BINDING_MARKER"
case "$1" in
  --version) printf 'row 1.0.27\n' ;;
  platforms) printf '%s\n' '{"release_architectures":[1],"windows_legacy_targets":[1]}' ;;
  gui)
    python3 - "$3" <<'PY'
import hashlib, json, sys
from pathlib import Path
p=Path(sys.argv[1]); p.parent.mkdir(parents=True)
image=b'fixture screenshot bytes, no actual Qt proof'
p.with_suffix('.png').write_bytes(image)
p.write_text(json.dumps(dict(success=True,frozen=True,qt_platform='cocoa',version='1.0.27',profile_persisted=True,profile_selected=True,window_visible=True,paint_colour_count=3,screenshot_sha256=hashlib.sha256(image).hexdigest())))
PY
    ;;
esac
"""


def setup_fixture(tmp_path, target, helpers):
    binding, _ = helpers
    originals, _, _ = binding.target_contract(target)
    for relative in originals.values():
        path = tmp_path / relative
        path.parent.mkdir(parents=True)
        path.write_text(CANARY)
        path.chmod(0o755)
    launcher = tmp_path / binding.APPIMAGE_LAUNCHER
    if target.startswith("linux-"):
        launcher.parent.mkdir(parents=True)
        launcher.write_text(
            '#!/usr/bin/env sh\nHERE="$(dirname "$(readlink -f "$0")")"\nexec "$HERE/usr/bin/row" "$@"\n'
        )
        launcher.chmod(0o755)
    image = None
    if target.startswith("linux-"):
        image = tmp_path / f"native-dist/linux/remote-ops-workspace-v1.0.27-{target}.AppImage"
        image.parent.mkdir(parents=True)
        image.write_text(
            '#!/usr/bin/env bash\nprintf "extract-fixture\\n" >> "$EXTRACTION_MARKER"\nmkdir -p squashfs-root/usr/bin\ncp "$EXTRACTED_FIXTURE_SOURCE" squashfs-root/usr/bin/row\nchmod +x squashfs-root/usr/bin/row\ncp "$EXTRACTED_LAUNCHER_SOURCE" squashfs-root/AppRun\nchmod +x squashfs-root/AppRun\n'
        )
        image.chmod(0o755)
    report = tmp_path / f"build/native-smoke/{target}/candidate-runtime-byte-binding.json"
    if target.startswith("macos-"):
        resources = tmp_path / binding.MAC_APP_SOURCE / "Contents/Resources"
        resources.mkdir()
        (resources / "policy.txt").write_text("packaged resource", encoding="utf-8")
        (resources.parent / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleShortVersionString": "1.0.27",
            "CFBundleVersion": "1.0.27",
        }))
    value = binding.initialize(tmp_path, target, report, image)
    return report, value, image


def fill_report(binding, target, root, report, package, *, installers=()):
    outputs, paths, probes = binding.target_contract(target)
    for public_path, phase, probe in sorted(probes):
        binding.check(report, target, root / outputs[paths[public_path]], public_path, phase, probe)
    if package:
        for phase in ("install", "reinstall"):
            binding.check(
                report, target, package, "appimage/runtime.AppImage", phase, "extract", True
            )
            for probe in ("version", "platforms"):
                binding.check(
                    report,
                    target,
                    root / binding.APPIMAGE_LAUNCHER,
                    "appimage/AppRun",
                    phase,
                    probe,
                    True,
                )
    if target.startswith("macos-"):
        for public_path, phase in sorted(binding.MAC_BUNDLE_STAGES):
            binding.check_app_bundle(report, target, root / binding.MAC_APP_SOURCE, public_path, phase)
    binding.complete(report, target, installers=installers)
    return json.loads(report.read_text())



@pytest.mark.parametrize("target", ["macos-x64", "linux-x86_64", "linux-aarch64"])
@pytest.mark.parametrize("changed", [False, True])
def test_native_smoke_binds_installer_bytes(helpers, tmp_path, target, changed):
    binding, _ = helpers
    report, _, appimage = setup_fixture(tmp_path, target, helpers)
    suffixes = ("deb", "rpm") if appimage else ("dmg", "pkg")
    installers = [tmp_path / f"remote-ops-workspace-v1.0.27-{target}.{suffix}" for suffix in suffixes]
    for installer in installers:
        installer.write_bytes(installer.name.encode())
    if appimage:
        installers.append(appimage)
    initial = binding.initialize(tmp_path, target, report, appimage, installers=installers)
    if changed:
        installers[1].write_bytes(b"different installer")
        with pytest.raises(ValueError, match="installer bytes changed during native smoke"):
            fill_report(binding, target, tmp_path, report, appimage, installers=installers)
        assert json.loads(report.read_text())["smoke_complete"] is False
    else:
        final = fill_report(binding, target, tmp_path, report, appimage, installers=installers)
        assert final["smoke_complete"] is True
        assert final["installer_sha256"] == initial["installer_sha256"] == {
            installer.name: binding.digest(installer) for installer in installers
        }


@pytest.mark.parametrize("target", TARGETS)
def test_complete_receipt_matches_real_finish_contract(helpers, tmp_path, target):
    binding, proof = helpers
    report, _, package = setup_fixture(tmp_path, target, helpers)
    value = fill_report(binding, target, tmp_path, report, package)
    outputs, _, _ = binding.target_contract(target)
    archives = [
        dict(path=path, artifact_sha256=binding.digest(tmp_path / path), toc=["fixture"])
        for path in outputs.values()
    ]
    assets = (
        [dict(path=package.relative_to(tmp_path).as_posix(), sha256=binding.digest(package))]
        if package
        else []
    )
    launchers = (
        [
            dict(
                path=binding.APPIMAGE_LAUNCHER,
                sha256=binding.digest(tmp_path / binding.APPIMAGE_LAUNCHER),
            )
        ]
        if package
        else []
    )
    proof.validate_posix_byte_binding(value, archives, target, assets, launchers, root=tmp_path)
    assert value["status"] == "bound" and value["smoke_complete"] is True
    assert str(tmp_path) not in report.read_text()


@pytest.mark.parametrize(
    "change",
    (
        "target",
        "schema",
        "status",
        "incomplete",
        "required",
        "missing-probe",
        "wrong-stage",
        "wrong-role",
        "wrong-expected",
        "wrong-observed",
        "unmatched",
        "archive-error",
        "archive-bytes",
        "duplicate-archive",
        "package-bytes",
        "package-missing",
        "package-probe-missing",
        "launcher-bytes",
        "launcher-probe-missing",
        "wrong-launcher-path",
        "wrong-runtime-path",
    ),
)
def test_finish_refuses_forged_or_incomplete_receipt(helpers, tmp_path, change):
    binding, proof = helpers
    target = "linux-x86_64"
    report, _, package = setup_fixture(tmp_path, target, helpers)
    value = fill_report(binding, target, tmp_path, report, package)
    archive = dict(
        path="build/native/linux/pyinstaller-dist/row",
        artifact_sha256=value["expected_executables"][0]["sha256"],
        toc=["fixture"],
    )
    archives = [archive]
    assets = [dict(path=package.relative_to(tmp_path).as_posix(), sha256=binding.digest(package))]
    launchers = [
        dict(
            path=binding.APPIMAGE_LAUNCHER,
            sha256=binding.digest(tmp_path / binding.APPIMAGE_LAUNCHER),
        )
    ]
    if change == "target":
        value["target"] = "linux-aarch64"
    elif change == "schema":
        value["schema_version"] = True
    elif change == "status":
        value["status"] = "pending"
    elif change == "incomplete":
        value["smoke_complete"] = False
    elif change == "required":
        value["required_paths"].pop()
    elif change == "missing-probe":
        value["observations"].pop()
    elif change == "wrong-stage":
        value["observations"][0]["phase"] = "arbitrary"
    elif change == "wrong-role":
        value["observations"][0]["role"] = "gui"
    elif change == "wrong-expected":
        value["expected_executables"][0]["sha256"] = "0" * 64
    elif change == "wrong-observed":
        value["observations"][0]["observed_sha256"] = "0" * 64
    elif change == "unmatched":
        value["observations"][0]["matched"] = False
    elif change == "archive-error":
        archive["inventory_error"] = "fixture"
    elif change == "archive-bytes":
        archive["artifact_sha256"] = "0" * 64
    elif change == "duplicate-archive":
        archives.append(copy.deepcopy(archive))
    elif change == "package-bytes":
        assets[0]["sha256"] = "0" * 64
    elif change == "package-missing":
        value["expected_packages"] = []
    elif change == "wrong-launcher-path":
        next(row for row in value["expected_packages"] if row["role"] == "appimage-launcher")[
            "path"
        ] = "build/native/linux/other-AppRun"
        launchers[0]["path"] = "build/native/linux/other-AppRun"
    elif change == "wrong-runtime-path":
        next(row for row in value["expected_packages"] if row["role"] == "appimage-runtime")[
            "path"
        ] = "native-dist/linux/remote-ops-workspace-v1.0.27-linux-aarch64.AppImage"
        assets[0]["path"] = "native-dist/linux/remote-ops-workspace-v1.0.27-linux-aarch64.AppImage"
    elif change == "launcher-bytes":
        launchers[0]["sha256"] = "0" * 64
    elif change == "launcher-probe-missing":
        value["package_observations"] = [
            row for row in value["package_observations"] if row["role"] != "appimage-launcher"
        ]
    else:
        value["package_observations"].pop()
    with pytest.raises(ValueError):
        proof.validate_posix_byte_binding(value, archives, target, assets, launchers)


@pytest.mark.parametrize("change", ("missing", "duplicate", "different-content", "forged-original", "old-schema"))
def test_macos_finish_requires_verified_bundle_inventory(helpers, tmp_path, change):
    binding, proof = helpers
    target = "macos-x64"
    report, _, _ = setup_fixture(tmp_path, target, helpers)
    value = fill_report(binding, target, tmp_path, report, None)
    launcher = binding.target_contract(target)[0]["gui"]
    archives = [dict(path=launcher, artifact_sha256=binding.digest(tmp_path / launcher), toc=["fixture"])]
    if change == "missing":
        value["app_bundle_observations"].pop()
    elif change == "duplicate":
        value["app_bundle_observations"][-1] = value["app_bundle_observations"][0]
    elif change == "different-content":
        value["app_bundle_observations"][0]["inventory"]["sha256"] = "1" * 64
    elif change == "forged-original":
        value["expected_app_bundle"]["sha256"] = "2" * 64
        for observation in value["app_bundle_observations"]:
            observation["inventory"]["sha256"] = "2" * 64
    else:
        value["schema_version"] = 1
    with pytest.raises(ValueError):
        proof.validate_posix_byte_binding(value, archives, target, [], root=tmp_path)


def test_macos_resource_mismatch_is_durable_even_when_launcher_matches(helpers, tmp_path):
    binding, _ = helpers
    target = "macos-arm64"
    report, _, _ = setup_fixture(tmp_path, target, helpers)
    source = tmp_path / binding.MAC_APP_SOURCE
    installed = tmp_path / binding.MAC_APP
    shutil.copytree(source, installed)
    (installed / "Contents/Resources/policy.txt").write_text("changed resource", encoding="utf-8")
    assert binding.digest(source / "Contents/MacOS/Remote Ops Workspace") == binding.digest(
        installed / "Contents/MacOS/Remote Ops Workspace",
    )
    with pytest.raises(ValueError, match="bundle byte mismatch"):
        binding.check_app_bundle(report, target, installed, f"pkg/{binding.MAC_APP}", "reinstall")
    value = json.loads(report.read_text())
    assert value["status"] == "mismatch" and value["app_bundle_observations"][-1]["matched"] is False
    with pytest.raises(ValueError):
        binding.complete(report, target)


def test_macos_bundle_fingerprints_literal_links_without_following_them(helpers, tmp_path):
    binding, _ = helpers
    app = tmp_path / binding.MAC_APP
    app.mkdir()
    library = app / "lib"
    library.mkdir()
    (library / "payload").write_bytes(b"component")
    link = app / "Current"
    try:
        link.symlink_to("lib", target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links are unavailable on this host")
    original = binding.app_bundle_inventory(app)
    assert original["entries"] == 3
    link.unlink()
    link.symlink_to("./lib", target_is_directory=True)
    assert binding.app_bundle_inventory(app) != original
    with pytest.raises(ValueError, match="root must be a directory"):
        binding.app_bundle_inventory(link)


def test_macos_receipt_cannot_claim_unexpected_wrapper_binding(helpers, tmp_path):
    binding, proof = helpers
    target = "macos-x64"
    report, _, _ = setup_fixture(tmp_path, target, helpers)
    value = fill_report(binding, target, tmp_path, report, None)
    outputs, _, _ = binding.target_contract(target)
    archives = [
        dict(path=path, artifact_sha256=binding.digest(tmp_path / path), toc=["fixture"])
        for path in outputs.values()
    ]
    value["expected_packages"] = [dict(role="appimage-runtime")]
    with pytest.raises(ValueError):
        proof.validate_posix_byte_binding(value, archives, target, [])


@pytest.mark.parametrize("error", ("empty-toc", "wrong-hash"))
def test_initialization_refuses_uninspected_original(helpers, tmp_path, monkeypatch, error):
    binding, proof = helpers
    original = tmp_path / "build/native/linux/pyinstaller-dist/row"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"never launched")
    image = tmp_path / "fixture-linux-x86_64.AppImage"
    image.write_bytes(b"never launched wrapper")
    monkeypatch.setattr(
        proof,
        "archive_inventory",
        lambda path: dict(
            artifact_sha256="0" * 64 if error == "wrong-hash" else binding.digest(path),
            toc=[] if error == "empty-toc" else [1],
        ),
    )
    report = tmp_path / "report.json"
    with pytest.raises(ValueError):
        binding.initialize(tmp_path, "linux-x86_64", report, image)
    assert not report.exists()


def test_mismatch_is_durable_and_cannot_be_completed(helpers, tmp_path):
    binding, _ = helpers
    target = "linux-x86_64"
    report, _, _ = setup_fixture(tmp_path, target, helpers)
    wrong = tmp_path / "private-fixture-row"
    wrong.write_bytes(b"wrong bytes")
    with pytest.raises(ValueError, match="byte mismatch before probe"):
        binding.check(report, target, wrong, "deb/usr/bin/row", "install", "version")
    value = json.loads(report.read_text())
    assert value["status"] == "mismatch" and value["observations"][0][
        "observed_sha256"
    ] == binding.digest(wrong)
    assert str(wrong) not in report.read_text()
    with pytest.raises(ValueError):
        binding.complete(report, target)


def functions(source, names):
    """Load only actual Bash function bodies, never the package installer main."""
    lines = source.read_text().splitlines(keepends=True)
    chunks = []
    for name in names:
        start = next(index for index, line in enumerate(lines) if line.rstrip() == name + "() {")
        end = next(index for index in range(start + 1, len(lines)) if lines[index].rstrip() == "}")
        chunks.append("".join(lines[start : end + 1]))
    return "\n".join(chunks)


def shell_fixture(tmp_path, target, helpers):
    binding, _ = helpers
    report, _, package = setup_fixture(tmp_path, target, helpers)
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ("candidate_posix_byte_binding.py", "candidate_native_proof.py", "release_evidence_file.py"):
        shutil.copyfile(SCRIPTS / name, scripts / name)
    original = tmp_path / next(iter(binding.target_contract(target)[0].values()))
    actual = (
        tmp_path / "actual/Remote Ops Workspace.app/Contents/MacOS/Remote Ops Workspace"
        if target.startswith("macos-")
        else tmp_path / "actual/row"
    )
    if target.startswith("macos-"):
        shutil.copyfile(SCRIPTS / "macos_bundle_version.py", scripts / "macos_bundle_version.py")
        shutil.copytree(tmp_path / binding.MAC_APP_SOURCE, actual.parents[2], symlinks=True)
    else:
        actual.parent.mkdir(parents=True)
        shutil.copyfile(original, actual)
    actual.chmod(0o755)
    smoke = report.parent
    env = {
        **os.environ,
        "ROOT": str(tmp_path),
        "BINDING_TARGET": target,
        "BINDING_REPORT": str(report),
        "SMOKE_ROOT": str(smoke),
        "VERSION": "1.0.27",
        "APP_EXECUTABLE_NAME": "Remote Ops Workspace",
        "APP_NAME": binding.MAC_APP,
        "NATIVE_BINDING_MARKER": str(tmp_path / "launch-marker"),
        "EXTRACTION_MARKER": str(tmp_path / "extract-marker"),
        "EXTRACTED_FIXTURE_SOURCE": str(actual),
        "EXTRACTED_LAUNCHER_SOURCE": str(tmp_path / binding.APPIMAGE_LAUNCHER),
        "STAGED_APPIMAGE": str(package) if package else "",
    }
    names = (
        ("candidate_check_app", "candidate_check_bundle", "verify_app_runtime_resources", "verify_app_gui")
        if target.startswith("macos-")
        else (
            "run_row_command",
            "verify_row_runtime_resources",
            "verify_row",
            "prepare_appimage_probe",
        )
    )
    code = functions(
        SCRIPTS
        / ("smoke_macos_native.sh" if target.startswith("macos-") else "smoke_linux_native.sh"),
        names,
    )
    return report, package, actual, env, code


def bash_run(tmp_path, code, env):
    return subprocess.run(
        [BASH, "-c", "set -euo pipefail\n" + code],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


@pytest.mark.skipif(BASH is None, reason="actual Bash native fixture requires POSIX host")
@pytest.mark.parametrize("signed", (False, True))
def test_macos_smoke_binds_installers_in_signed_mode(tmp_path, signed):
    script = (SCRIPTS / "smoke_macos_native.sh").read_text()
    setup = script[script.index('BINDING_TARGET="macos-') : script.index("\ncandidate_check_app()")]
    completion = script.split('require_pkg_absent "PKG uninstall"\n', 1)[1].split('\necho ', 1)[0]
    env = {
        **os.environ,
        "ARCH": "arm64",
        "ROOT": "/build root",
        "SMOKE_ROOT": "/smoke root",
        "DMG": "/build root/candidate image.dmg",
        "PKG": "/build root/candidate installer.pkg",
        "REQUIRE_RELEASE_SIGNING": "true" if signed else "false",
    }
    # Capture the actual argv, including paths with spaces, at both ends of the smoke.
    capture = r'''python3() { printf '%s\0' "$@"; printf '\n'; }'''
    result = bash_run(tmp_path, "\n".join((capture, setup, completion)), env)
    assert result.returncode == 0, result.stderr
    arguments = [line.removesuffix("\0").split("\0") for line in result.stdout.splitlines()]
    common = ["--target", "macos-arm64", "--report", "/smoke root/candidate-runtime-byte-binding.json"]
    if signed:
        common.extend(("--installer", env["DMG"], "--installer", env["PKG"]))
    helper = "scripts/candidate_posix_byte_binding.py"
    assert arguments == [[helper, "init", "--root", env["ROOT"], *common], [helper, "complete", *common]]


@pytest.mark.skipif(BASH is None, reason="actual Bash native fixture requires POSIX host")
@pytest.mark.parametrize("changed", (False, True))
def test_macos_smoke_bundle_check_stops_before_running_a_modified_app(helpers, tmp_path, changed):
    report, _, executable, env, code = shell_fixture(tmp_path, "macos-x64", helpers)
    app = executable.parents[2]
    if changed:
        (app / "Contents/Resources/policy.txt").write_text("different resource", encoding="utf-8")
    env["APP_PATH"] = str(app)
    result = bash_run(
        tmp_path,
        code + '\n'
        'candidate_check_bundle "$APP_PATH" pkg install\n'
        '"$APP_PATH/Contents/MacOS/Remote Ops Workspace" --version',
        env,
    )
    assert (result.returncode == 0) is not changed, result.stdout + result.stderr
    assert (tmp_path / "launch-marker").exists() is not changed
    assert json.loads(report.read_text())["app_bundle_observations"][-1]["matched"] is not changed


@pytest.mark.skipif(BASH is None, reason="actual Bash native fixture requires POSIX host")
def test_macos_smoke_rejects_wrong_finder_version_before_launch(helpers, tmp_path):
    _, _, executable, env, code = shell_fixture(tmp_path, "macos-arm64", helpers)
    env.update(APP_PATH=str(executable.parents[2]), VERSION="1.0.28")
    result = bash_run(
        tmp_path,
        code + '\ncandidate_check_bundle "$APP_PATH" pkg reinstall\n'
        '"$APP_PATH/Contents/MacOS/Remote Ops Workspace" --version',
        env,
    )
    assert result.returncode != 0 and "CFBundleShortVersionString" in result.stderr
    assert not (tmp_path / "launch-marker").exists()


@pytest.mark.skipif(BASH is None, reason="actual Bash native fixture requires POSIX host")
@pytest.mark.parametrize("existing", ("none", "bundle", "symlink", "receipt", "query-failed"))
def test_macos_pkg_preflight_refuses_an_existing_install(tmp_path, existing):
    bundle = tmp_path / "Remote Ops Workspace.app"
    if existing == "bundle":
        bundle.mkdir()
    if existing == "symlink":
        bundle.symlink_to(tmp_path / "absent")
    script = SCRIPTS / "smoke_macos_native.sh"
    mock = r"""
pkgutil() {
  [[ "$*" = --pkgs ]] || return 2
  case "$EXISTING" in
    query-failed) return 2 ;;
    receipt) printf '%s\n' "$APP_ID" ;;
    *) printf '%s\n' "$APP_ID.other" ;;
  esac
}
"""
    env = {
        **os.environ,
        "EXISTING": existing,
        "APP_ID": "io.github.remoteopsworkspace.app",
        "PKG_APP": str(bundle),
    }
    code = functions(script, ("require_pkg_absent",)) + mock + '\nrequire_pkg_absent "PKG preflight"'
    result = bash_run(tmp_path, code, env)
    assert (result.returncode == 0) is (existing == "none")


@pytest.mark.skipif(BASH is None, reason="actual Bash native fixture requires POSIX host")
@pytest.mark.parametrize("cleanup", ("removed", "forget-failed", "receipt-retained"))
def test_macos_pkg_uninstall_proves_receipt_cleanup(tmp_path, cleanup):
    script = SCRIPTS / "smoke_macos_native.sh"
    uninstall = script.read_text().split('echo "native installer smoke: PKG uninstall"\n', 1)[1]
    uninstall = uninstall.split("\n\n", 1)[0]
    mock = r"""
sudo() {
  case "$*" in
    "rm -rf $PKG_APP") : ;;
    "pkgutil --forget $APP_ID") [[ "$CLEANUP" != forget-failed ]] ;;
    *) return 2 ;;
  esac
}
pkgutil() {
  [[ "$*" = --pkgs ]] || return 2
  if [[ "$CLEANUP" = receipt-retained ]]; then printf '%s\n' "$APP_ID"; fi
}
"""
    env = {
        **os.environ,
        "CLEANUP": cleanup,
        "APP_ID": "io.github.remoteopsworkspace.app",
        "PKG_APP": str(tmp_path / "removed"),
    }
    code = functions(script, ("require_pkg_absent",)) + mock + uninstall
    result = bash_run(tmp_path, code, env)
    assert (result.returncode == 0) is (cleanup == "removed")


@pytest.mark.skipif(BASH is None, reason="actual Bash native fixture requires POSIX host")
@pytest.mark.parametrize("installed_version", ("1.0.27", "1.0.270", ""))
def test_macos_pkg_checks_installed_receipt_version(tmp_path, installed_version):
    script = SCRIPTS / "smoke_macos_native.sh"
    mock = r"""
pkgutil() {
  case "$*" in
    "--pkg-info $APP_ID")
      [[ -n "$INSTALLED_VERSION" ]] || return 2
      printf 'package-id: %s\nversion: %s\nvolume: /\nlocation: /\n' "$APP_ID" "$INSTALLED_VERSION"
      ;;
    "--files $APP_ID") printf '%s\n' "$APP_PATH" ;;
    *) return 2 ;;
  esac
}
"""
    app_path = "Applications/Remote Ops Workspace.app/Contents/MacOS/Remote Ops Workspace"
    bom = tmp_path / "bom.txt"
    bom.write_text("./" + app_path + "\n", encoding="utf-8")
    env = {
        **os.environ,
        "ROOT": str(SCRIPTS.parent),
        "APP_ID": "io.github.remoteopsworkspace.app",
        "APP_PATH": app_path,
        "PKG_BOM_PATHS": str(bom),
        "SMOKE_ROOT": str(tmp_path),
        "VERSION": "1.0.27",
        "INSTALLED_VERSION": installed_version,
    }
    code = functions(script, ("verify_pkg_receipt",)) + mock + '\nverify_pkg_receipt "PKG verify"'
    result = bash_run(tmp_path, code, env)
    assert (result.returncode == 0) is (installed_version == "1.0.27")

PROBES = [
    (target, path, phase, probe)
    for target in ("macos-x64", "linux-x86_64")
    for path, phase, probe in sorted(
        load(SCRIPTS / "candidate_posix_byte_binding.py", "binding_collect").target_contract(
            target
        )[2]
    )
]


@pytest.mark.skipif(BASH is None, reason="actual Bash native fixture requires POSIX host")
@pytest.mark.parametrize("target,path,phase,probe", PROBES)
def test_every_actual_smoke_function_blocks_wrong_bytes_before_zero_launch(
    helpers, tmp_path, target, path, phase, probe
):
    binding, _ = helpers
    report, _, actual, env, code = shell_fixture(tmp_path, target, helpers)
    actual.write_text(CANARY + "\n# changed package executable bytes\n")
    actual.chmod(0o755)
    env.update(ACTUAL=str(actual), PUBLIC_PATH=path, STAGE=phase, PROBE=probe)
    if target.startswith("macos-"):
        env["APP_PATH"] = str(actual.parents[2])
        function = "verify_app_gui" if probe == "gui" else "verify_app_runtime_resources"
        invocation = f'{function} "$APP_PATH" "fixture" "$PUBLIC_PATH" "$STAGE"'
    else:
        arguments = "--version" if probe == "version" else "platforms --json"
        invocation = (
            f'run_row_command "$ACTUAL" direct "$PUBLIC_PATH" "$STAGE" "$PROBE" {arguments}'
        )
    result = bash_run(tmp_path, code + "\n" + invocation, env)
    assert result.returncode != 0
    assert "byte mismatch before probe" in result.stdout + result.stderr
    assert not (tmp_path / "launch-marker").exists()
    value = json.loads(report.read_text())
    assert value["status"] == "mismatch" and value["observations"][-1]["matched"] is False
    assert value["observations"][-1]["observed_sha256"] == binding.digest(actual)


@pytest.mark.skipif(BASH is None, reason="actual Bash native fixture requires POSIX host")
@pytest.mark.parametrize("target,path,phase,probe", PROBES)
def test_every_actual_smoke_function_launches_identical_fixture_bytes(
    helpers, tmp_path, target, path, phase, probe
):
    report, _, actual, env, code = shell_fixture(tmp_path, target, helpers)
    env.update(ACTUAL=str(actual), PUBLIC_PATH=path, STAGE=phase, PROBE=probe)
    if target.startswith("macos-"):
        env["APP_PATH"] = str(actual.parents[2])
        function = "verify_app_gui" if probe == "gui" else "verify_app_runtime_resources"
        invocation = f'{function} "$APP_PATH" "fixture" "$PUBLIC_PATH" "$STAGE"'
    else:
        arguments = "--version" if probe == "version" else "platforms --json"
        invocation = (
            f'run_row_command "$ACTUAL" direct "$PUBLIC_PATH" "$STAGE" "$PROBE" {arguments}'
        )
    result = bash_run(tmp_path, code + "\n" + invocation, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "launch-marker").read_text().splitlines() == ["fixture-probe"]
    assert json.loads(report.read_text())["observations"][-1]["matched"] is True


@pytest.mark.skipif(BASH is None or sys.platform != "linux", reason="actual AppRun fixture requires a Linux shell host")
@pytest.mark.parametrize("wrong", ("wrapper", "extracted-row", "launcher", "none"))
def test_appimage_checks_exact_wrapper_before_extract_and_exact_extracted_row_before_probe(
    helpers, tmp_path, wrong
):
    report, package, actual, env, code = shell_fixture(tmp_path, "linux-x86_64", helpers)
    if wrong == "wrapper":
        package.write_text(package.read_text() + "\n# wrong wrapper\n")
    elif wrong == "extracted-row":
        actual.write_text(CANARY + "\n# wrong extracted row\n")
    elif wrong == "launcher":
        changed = tmp_path / "changed-AppRun"
        changed.write_text(
            (tmp_path / helpers[0].APPIMAGE_LAUNCHER).read_text() + "\n# wrong launcher bytes\n"
        )
        env["EXTRACTED_LAUNCHER_SOURCE"] = str(changed)
    result = bash_run(
        tmp_path,
        code
        + '\nprepare_appimage_probe install\nverify_row "$APPIMAGE_ROW" appimage fixture appimage/usr/bin/row install',
        env,
    )
    if wrong == "none":
        assert result.returncode == 0, result.stdout + result.stderr
        assert len((tmp_path / "launch-marker").read_text().splitlines()) == 2
    else:
        assert result.returncode != 0
        assert "byte mismatch before probe" in result.stdout + result.stderr
        assert not (tmp_path / "launch-marker").exists()
        assert json.loads(report.read_text())["status"] == "mismatch"
    assert (tmp_path / "extract-marker").exists() is (wrong != "wrapper")


@pytest.mark.skipif(BASH is None, reason="actual Bash native fixture requires POSIX host")
def test_zero_launch_canary_detects_a_guard_moved_after_execution(helpers, tmp_path):
    _, _, actual, env, code = shell_fixture(tmp_path, "linux-x86_64", helpers)
    actual.write_text(CANARY + "\n# wrong executable still launches if guard is misplaced\n")
    guard = """    python3 scripts/candidate_posix_byte_binding.py check --target "$BINDING_TARGET" --report "$BINDING_REPORT" \\
      --path "$row_bin" --public-path "$public_path" --stage "$phase" --probe "$probe" || return $?"""
    assert guard in code
    mutant = code.replace(guard, '    "$row_bin" "$@"\n' + guard, 1)
    env["ACTUAL"] = str(actual)
    result = bash_run(
        tmp_path,
        mutant + '\nrun_row_command "$ACTUAL" direct deb/usr/bin/row install version --version',
        env,
    )
    assert result.returncode != 0 and "byte mismatch before probe" in result.stdout + result.stderr
    assert (tmp_path / "launch-marker").read_text().splitlines() == ["fixture-probe"]


@pytest.mark.parametrize("target", ("macos-x64", "linux-x86_64"))
@pytest.mark.parametrize("missing", (False, True))
def test_actual_finish_fails_closed_when_successful_posix_smoke_lacks_binding(
    helpers, tmp_path, monkeypatch, target, missing
):
    binding, proof = helpers
    report, _, package = setup_fixture(tmp_path, target, helpers)
    if missing:
        report.unlink()
    else:
        fill_report(binding, target, tmp_path, report, package)
    source = {"head": "a" * 40, "tree": "b" * 40, "checkout_bytes_sha256": "c" * 64}
    output = tmp_path / "build/candidate-proof" / target
    output.mkdir(parents=True)
    proof.save(output / "bind.json", {"source": source})
    project = tmp_path / "src/remote_ops_workspace/__init__.py"
    project.parent.mkdir(parents=True)
    project.write_bytes(b"never imported source fixture")
    monkeypatch.setattr(proof, "ROOT", tmp_path)
    monkeypatch.setattr(proof, "fingerprint", lambda: source)
    monkeypatch.setattr(
        proof,
        "archive_inventory",
        lambda path: {
            "path": path.relative_to(tmp_path).as_posix(),
            "artifact_sha256": binding.digest(path),
            "toc": [{"name": "PYZ.pyz"}],
            "pyz_toc": {module: [0, 1, 1] for module in proof.GUI_PYZ_REQUIRED_MODULES},
        },
    )
    monkeypatch.setattr(
        proof.importlib.util, "find_spec", lambda *_args: types.SimpleNamespace(origin=str(project))
    )
    monkeypatch.setattr(proof.importlib.metadata, "distributions", lambda: [])
    monkeypatch.setattr(
        proof.subprocess,
        "run",
        lambda *_args, **_kwargs: types.SimpleNamespace(
            returncode=0, stdout=b'{"installed":[]}', stderr=b""
        ),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "proof.py",
            "finish",
            "--target",
            target,
            "--expected-sha",
            source["head"],
            "--asset-dir",
            "native-dist/linux" if package else "native-dist/macos",
            "--native-build-outcome",
            "success",
            "--native-smoke-outcome",
            "success",
        ],
    )
    if missing:
        with pytest.raises(RuntimeError, match="binding report is missing"):
            proof.main()
    else:
        assert proof.main() == 0
    finish = json.loads((output / "finish.json").read_text())
    assert finish["native_executable_byte_binding"]["status"] == (
        "not-bound" if missing else "bound"
    )
    assert finish["native_pyinstaller_inventory_complete"] is True
