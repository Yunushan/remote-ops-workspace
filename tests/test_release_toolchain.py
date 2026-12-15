import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def test_release_toolchain_checker_passes_current_tree() -> None:
    checker = _load_release_toolchain_checker()
    assert checker.main() == 0


@pytest.mark.parametrize("change", ["image", "professional-wheel-downloader"])
def test_qt_fixture_rejects_a_mismatched_python_version(tmp_path: Path, monkeypatch, change: str) -> None:
    checker = _load_release_toolchain_checker()
    toolchain = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    dockerfile = Path("docker/Dockerfile.editor-release-evidence")
    workflows = Path(".github/workflows")
    professional = workflows / "professional-deployment-evidence.yml"
    for path in (dockerfile, professional, workflows / "connected-editor-evidence.yml", workflows / "macro-replay-evidence.yml"):
        destination = tmp_path / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
    monkeypatch.setattr(checker, "ROOT", tmp_path)
    if change == "image":
        path = tmp_path / dockerfile
        source = path.read_text(encoding="utf-8")
        path.write_text(source.replace("python:3.14.10-", "python:3.15.1-", 1), encoding="utf-8")
        expected = f"{dockerfile.as_posix()} must use the pinned release Python 3.14.10 for the Qt fixture"
    else:
        path = tmp_path / professional
        before, separator, job = path.read_text(encoding="utf-8").partition("  capture-policy:\n")
        job = job.replace('python-version: "3.14.10"', 'python-version: "3.15.1"', 1)
        path.write_text(before + separator + job, encoding="utf-8")
        expected = f"{professional.name} job capture-policy must select Python 3.14.10 before downloading the Qt fixture wheels"
    assert checker.check_qt_fixture_python(toolchain) == [expected]


def test_release_signing_refuses_missing_timestamp_or_package_verification() -> None:
    checker = _load_release_toolchain_checker()
    windows = Path("scripts/make_windows_native.ps1").read_text(encoding="utf-8")
    signer = Path("scripts/sign_windows_artifact.ps1").read_text(encoding="utf-8")
    smoke = Path("scripts/smoke_windows_native.ps1").read_text(encoding="utf-8")
    macos = Path("scripts/make_macos_native.sh").read_text(encoding="utf-8")
    notary = Path("scripts/macos_notarization.py").read_text(encoding="utf-8")
    assert checker.check_native_signing_verification(windows, signer, smoke, macos, notary) == []
    missing_timestamp = signer.replace('"/tw", ', "", 1)
    assert missing_timestamp != signer
    errors = checker.check_native_signing_verification(windows, missing_timestamp, smoke, macos, notary)
    assert any("timestamp verification" in error for error in errors)
    for artifact in ("RowExe", "RowGuiExe"):
        changed = windows.replace(f"Sign-NativeArtifact ${artifact}\n", f"Sign-NativeArtifact ${artifact}Copy\n", 1)
        errors = checker.check_native_signing_verification(changed, signer, smoke, macos, notary)
        assert f"Windows production signing must sign ${artifact} before copying it into the packages" in errors
    for original, replacement in (("SignedUninstaller=yes", "SignedUninstaller=no"), ("@CompilerArgs $Iss", "$Iss")):
        errors = checker.check_native_signing_verification(windows.replace(original, replacement, 1), signer, smoke, macos, notary)
        assert any("signed uninstaller" in error for error in errors)
    changed_smoke = smoke.replace("Assert-TimestampedAuthenticode $Uninstaller.FullName", "Write-Host $Uninstaller.FullName")
    errors = checker.check_native_signing_verification(windows, signer, changed_smoke, macos, notary)
    assert any("uninstaller before running it" in error for error in errors)
    for package in ("DMG", "PKG"):
        command = f'  "$PYTHON_BIN" scripts/macos_notarization.py "${package}"'
        assert command in macos
        errors = checker.check_native_signing_verification(windows, signer, smoke, macos.replace(command, f"# {command}", 1), notary)
        assert any("verify both final packages" in error for error in errors)
    without_ticket_validation = notary.replace('"stapler", "validate"', '"stapler", "staple"', 1)
    errors = checker.check_native_signing_verification(windows, signer, smoke, macos, without_ticket_validation)
    assert any("verify both final packages" in error for error in errors)


@pytest.mark.parametrize(("before", "after"), [
    ('"/tr", $Timestamp.AbsoluteUri, "/td", "SHA256"', '"/td", "SHA256", "/tr", $Timestamp.AbsoluteUri'),
    ('"/td", "SHA256"', '"/td", "SHA1"'),
    ('Invoke-SignTool $SignTool $SignArgs', 'Invoke-SignTool $SignTool $OtherArgs'),
])
def test_windows_authenticode_requires_timestamp_digest_after_url(before: str, after: str) -> None:
    checker = _load_release_toolchain_checker()
    windows = Path("scripts/sign_windows_artifact.ps1").read_text(encoding="utf-8")
    xp = Path("scripts/make_windows_xp_legacy.ps1").read_text(encoding="utf-8")
    assert checker.check_windows_timestamp_digest(windows, xp) == []

    changed = windows.replace(before, after, 1)
    assert changed != windows
    assert checker.check_windows_timestamp_digest(changed, xp) == [
        "Windows native signing must select SHA256 after the RFC 3161 timestamp URL",
    ]


@pytest.mark.parametrize("certificate_argument", ["", " -CertificatePath $Certificate"])
def test_xp_signing_requires_the_shared_signer_for_both_certificate_sources(certificate_argument: str) -> None:
    checker = _load_release_toolchain_checker()
    signer = Path("scripts/sign_windows_artifact.ps1").read_text(encoding="utf-8")
    xp = Path("scripts/make_windows_xp_legacy.ps1").read_text(encoding="utf-8")
    command = f"& $ArtifactSigner -ArtifactPath $Path{certificate_argument}\n"
    assert command in xp
    xp = xp.replace(command, 'Write-Host "signing bypassed"\n')
    assert checker.check_windows_timestamp_digest(signer, xp) == [
        "Windows XP signing must use the shared Authenticode and timestamp verifier",
    ]


def test_release_toolchain_pins_exact_native_python_patch_in_every_release_job() -> None:
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    promotion = Path(".github/workflows/release-promotion.yml").read_text(encoding="utf-8")
    certification = Path(".github/workflows/release-certification.yml").read_text(encoding="utf-8")

    assert manifest["python"]["version"] == "3.14.10"
    assert 'python-version: "3.12"' not in workflow
    assert workflow.count('python-version: "3.14.10"') == 6
    assert promotion.count('python-version: "3.14.10"') == 1
    assert certification.count('python-version: "3.14.10"') == 1


@pytest.mark.parametrize("mutation", ["presence-only", "file-metadata", "no-final-probe"])
def test_release_toolchain_rejects_unverified_preinstalled_inno(mutation) -> None:
    checker = _load_release_toolchain_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    if mutation == "presence-only":
        workflow = workflow.replace(
            'if ($InnoVersion -ne "6.7.1") {',
            'if (-not (Test-Path -LiteralPath $InnoCompiler)) {',
            1,
        )
    elif mutation == "file-metadata":
        workflow = workflow.replace(
            '& $InnoCompiler /O- "/O$InnoProbeDirectory" $InnoProbe 2>&1',
            '(Get-Item -LiteralPath $InnoCompiler).VersionInfo.FileVersion',
            1,
        )
    else:
        workflow = workflow.replace(
            'if ($InnoVersion -ne "6.7.1") { throw "Expected Inno Setup 6.7.1, got $InnoVersion" }',
            'Write-Host "Trust installed compiler without rechecking"',
            1,
        )

    assert checker.check_windows_inno_compiler(workflow, "6.7.1")


@pytest.mark.skipif(sys.platform != "win32", reason="executes the real Windows toolchain step")
@pytest.mark.parametrize(
    ("preinstalled", "replacement", "succeeds", "installations"),
    [("6.7.1", "6.7.1", True, 0), ("6.3.3", "6.7.1", True, 1), ("6.3.3", "6.3.3", False, 1)],
)
def test_windows_toolchain_checks_preinstalled_engine_and_replacement(
    tmp_path, preinstalled, replacement, succeeds, installations
) -> None:
    powershell = shutil.which("pwsh") or shutil.which("powershell")
    assert powershell is not None
    compiler = tmp_path / "iscc.ps1"
    version = tmp_path / "engine-version.txt"
    probes = tmp_path / "compiler-probes.txt"
    installs = tmp_path / "package-installs.txt"

    def literal(path):
        return "'" + str(path).replace("'", "''") + "'"

    version.write_text(preinstalled, encoding="utf-8")
    compiler.write_text(
        f"Add-Content -LiteralPath {literal(probes)} -Value 'compiled'\n"
        # File metadata can describe the loader version; only engine output counts.
        "Write-Output 'File metadata version: 6.7.1'\n"
        f"$Engine = Get-Content -LiteralPath {literal(version)} -Raw\n"
        "Write-Output \"Compiler engine version: Inno Setup $($Engine.Trim())\"\n"
        "exit 0\n",
        encoding="utf-8",
    )
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    step = workflow.split("      - name: Install Windows installer toolchains\n", 1)[1]
    step = step.split("      - name:", 1)[0].split("        run: |\n", 1)[1]
    step = "\n".join(line[10:] for line in step.splitlines())
    step = step.replace(
        '$InnoCompiler = "${env:ProgramFiles(x86)}\\Inno Setup 6\\ISCC.exe"',
        f"$InnoCompiler = {literal(compiler)}",
        1,
    )
    runner = tmp_path / "run-toolchain.ps1"
    runner.write_text(
        "$ErrorActionPreference = 'Stop'\n"
        f"$env:RUNNER_TEMP = {literal(tmp_path)}\n"
        f"$env:GITHUB_PATH = {literal(tmp_path / 'github-path.txt')}\n"
        "function choco {\n"
        f"  Add-Content -LiteralPath {literal(installs)} -Value 'installed'\n"
        f"  Set-Content -LiteralPath {literal(version)} -Value '{replacement}'\n"
        "  $global:LASTEXITCODE = 0\n}\n"
        "function dotnet { $global:LASTEXITCODE = 0 }\n" + step,
        encoding="utf-8",
    )
    result = subprocess.run(
        [powershell, "-NoProfile", "-File", str(runner)],
        capture_output=True, text=True, timeout=30, check=False,
    )

    assert (result.returncode == 0) is succeeds, result.stdout + result.stderr
    assert len(probes.read_text(encoding="utf-8-sig").splitlines()) == 2
    assert (len(installs.read_text(encoding="utf-8-sig").splitlines()) if installs.exists() else 0) == installations
    if not succeeds:
        assert "Expected Inno Setup 6.7.1" in result.stderr


def test_release_toolchain_checker_requires_pinned_python_build_backend() -> None:
    checker = _load_release_toolchain_checker()
    toolchain = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    pyproject, replacements = re.subn(
        r'(?m)^requires = \["setuptools==[^"]+", "wheel==[^"]+"\]$',
        'requires = ["setuptools>=77", "wheel"]',
        Path("pyproject.toml").read_text(encoding="utf-8"),
        count=1,
    )
    assert replacements == 1

    errors = checker.check_python_build_backend(toolchain, pyproject)

    assert errors == [
        "pyproject.toml build-system.requires must pin setuptools and wheel to "
        "configs/release_toolchain.json"
    ]


def test_release_toolchain_checker_rejects_mutable_appimagetool_download() -> None:
    checker = _load_release_toolchain_checker()
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    script = Path("scripts/make_linux_native.sh").read_text(encoding="utf-8").replace(
        "releases/download/${APPIMAGETOOL_VERSION}/",
        "releases/download/continuous/",
        1,
    )

    errors = checker.check_linux_appimagetool_script(manifest, script)

    assert any("mutable continuous tag" in error for error in errors)


def test_release_toolchain_checker_rejects_appimagetool_digest_drift() -> None:
    checker = _load_release_toolchain_checker()
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    manifest["native_toolchains"]["linux"][1]["sha256"]["x86_64"] = "0" * 64

    errors = checker.check_linux_appimagetool_script(manifest)

    assert any("SHA-256 pins must match every supported architecture" in error for error in errors)


def test_release_toolchain_checker_rejects_mutable_or_unverified_appimage_runtime() -> None:
    checker = _load_release_toolchain_checker()
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    script = Path("scripts/make_linux_native.sh").read_text(encoding="utf-8")
    script = script.replace('--runtime-file "$APPIMAGE_RUNTIME"', '"$APPIMAGE_RUNTIME"', 1)

    errors = checker.check_linux_appimagetool_script(manifest, script)

    assert any("explicit reviewed AppImage runtime input" in error for error in errors)


def test_release_toolchain_checker_rejects_commented_checksum_verification() -> None:
    checker = _load_release_toolchain_checker()
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    script = Path("scripts/make_linux_native.sh").read_text(encoding="utf-8").replace(
        'echo "${EXPECTED_APPIMAGE_RUNTIME_SHA256}  ${APPIMAGE_RUNTIME}" | sha256sum -c -',
        '# echo "${EXPECTED_APPIMAGE_RUNTIME_SHA256}  ${APPIMAGE_RUNTIME}" | sha256sum -c -',
        1,
    )

    errors = checker.check_linux_appimagetool_script(manifest, script)

    assert any("mandatory AppImage runtime checksum verification" in error for error in errors)


def test_release_constraints_match_manifest() -> None:
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    expected = {
        checker_name(row["name"]): row["version"]
        for row in manifest["python_packages"]
    }
    actual = {}
    for line in Path("requirements-release.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, version = line.split("==", 1)
        actual[checker_name(name)] = version
    assert actual == expected


def test_release_toolchain_records_pyqt6_forward_compatibility_policy() -> None:
    checker = _load_release_toolchain_checker()
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))

    assert checker.check_pyqt6_support(manifest) == []


def test_release_toolchain_rejects_pyqt6_policy_without_future_target() -> None:
    checker = _load_release_toolchain_checker()
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    manifest["pyqt6_support"]["forward_compatibility_target"] = "6.10.0"

    errors = checker.check_pyqt6_support(manifest)

    assert "pyqt6_support versions must satisfy minimum < forward-compatibility target < maximum" in errors


def test_release_toolchain_checker_requires_complete_pyqt6_runtime() -> None:
    checker = _load_release_toolchain_checker()
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    manifest["python_packages"] = [
        row for row in manifest["python_packages"] if row["name"] != "PyQt6-Qt6"
    ]

    errors = checker.check_pyqt6_support(manifest)

    assert "release toolchain must pin the complete PyQt6 runtime: pyqt6-qt6" in errors


def test_windows_x86_constraints_exclude_unavailable_security_backend() -> None:
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    profile = manifest["python"]["compatibility_profiles"][0]
    excluded = {checker_name(name) for name in profile["excluded_packages"]}
    expected = {
        checker_name(row["name"]): row["version"]
        for row in manifest["python_packages"]
        if checker_name(row["name"]) not in excluded
    }
    expected.update(
        {checker_name(name): version for name, version in profile["package_overrides"].items()}
    )
    actual = {}
    for line in Path(profile["constraints_file"]).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, version = line.split("==", 1)
        actual[checker_name(name)] = version

    assert profile["name"] == "windows-x86-vault-fail-closed"
    assert profile["targets"] == ["windows-x86"]
    assert profile["package_overrides"] == {}
    assert excluded == {"bcrypt", "cryptography", "truststore", "pyftpdlib", "pyopenssl", "pyasyncore", "pyasynchat"}
    assert profile["security_backend"] == {
        "feature": "encrypted-vault",
        "state": "unavailable-fail-closed",
        "minimum_safe_cryptography": "50.0.0",
    }
    assert actual == expected


def test_release_toolchain_checker_requires_arm64_openssl_hardening() -> None:
    checker = _load_release_toolchain_checker()
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8").replace(
        '$env:OPENSSL_NO_VENDOR = "1"',
        '$env:OPENSSL_NO_VENDOR = "0"',
    )

    errors = checker.check_workflow(manifest, workflow)

    assert any("no untracked vendored OpenSSL fallback" in error for error in errors)


def test_release_toolchain_requires_arm64_overlay() -> None:
    checker = _load_release_toolchain_checker()
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    errors = checker.check_workflow(manifest, workflow.replace("--overlay-triplets=", "--overlay-ports="))
    assert any("ARM64 vcpkg install" in error for error in errors)


def test_release_toolchain_checker_requires_pinned_arm64_build_isolation_policy() -> None:
    checker = _load_release_toolchain_checker()
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8").replace(
        "--no-cache-dir --no-build-isolation --only-binary=:all: --no-binary=cryptography,pyftpdlib",
        "--no-cache-dir --only-binary=:all: --no-binary=cryptography,pyftpdlib",
    )

    errors = checker.check_workflow(manifest, workflow)

    assert any("deterministic Windows ARM64 cryptography source build" in error for error in errors)


def test_release_toolchain_checker_requires_bcrypt_build_and_runtime_checks() -> None:
    checker = _load_release_toolchain_checker()
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    stale = workflow.replace("--no-binary=bcrypt,cryptography,", "--no-binary=cryptography,").replace(
        "assert bcrypt.__version__ ==", "assert 'stale' ==", 1,
    )
    errors = checker.check_workflow(manifest, stale)
    assert any("pinned bcrypt runtime version" in error for error in errors)
    assert any("Intel macOS bcrypt and cryptography source build" in error for error in errors)


def test_release_toolchain_checker_requires_current_cryptography_version_in_workflow() -> None:
    checker = _load_release_toolchain_checker()
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    expected = next(
        row["version"] for row in manifest["python_packages"] if row["name"] == "cryptography"
    )
    stale = workflow.replace(
        f'$ExpectedCryptography = "{expected}"',
        '$ExpectedCryptography = "50.0.0"',
        1,
    ).replace(
        f"assert cryptography.__version__ == '{expected}'",
        "assert cryptography.__version__ == '50.0.0'",
    )

    errors = checker.check_workflow(manifest, stale)

    assert any("both Windows x64 and ARM64 branches" in error for error in errors)
    assert any("Linux maintained cryptography version assertion" in error for error in errors)


def test_release_toolchain_checker_requires_packaged_msi_vault_smoke() -> None:
    checker = _load_release_toolchain_checker()
    script = Path("scripts/smoke_windows_native.ps1").read_text(encoding="utf-8").replace(
        'Test-RowVault $MsiRow "MSI install" $ExpectedVaultBackend',
        'Write-Host "MSI vault smoke disabled"',
    )

    errors = checker.check_windows_native_smoke(script)

    assert any("installed MSI vault smoke" in error for error in errors)


def test_release_toolchain_checker_requires_expected_x86_vault_failure_capture() -> None:
    checker = _load_release_toolchain_checker()
    script = Path("scripts/smoke_windows_native.ps1").read_text(encoding="utf-8").replace(
        '$ErrorActionPreference = "Continue"',
        '$ErrorActionPreference = "Stop"',
    )

    errors = checker.check_windows_native_smoke(script)

    assert any("expected-failure native command handling" in error for error in errors)


def test_release_toolchain_is_recorded_in_manifest(tmp_path: Path) -> None:
    make_release = _load_make_release()
    old_root = make_release.ROOT
    old_toolchain = make_release.RELEASE_TOOLCHAIN
    make_release.ROOT = tmp_path
    make_release.RELEASE_TOOLCHAIN = tmp_path / "configs" / "release_toolchain.json"
    try:
        (tmp_path / "configs").mkdir()
        make_release.RELEASE_TOOLCHAIN.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "python": {
                        "version": "3.12",
                        "constraints_file": "requirements-release.txt",
                        "source_date_epoch": 1704067200,
                    },
                    "python_packages": [],
                    "native_toolchains": {},
                }
            ),
            encoding="utf-8",
        )
        dist = tmp_path / "dist"
        dist.mkdir()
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
        manifest = json.loads((tmp_path / manifest_rel).read_text(encoding="utf-8"))
    finally:
        make_release.ROOT = old_root
        make_release.RELEASE_TOOLCHAIN = old_toolchain

    assert manifest["toolchain"]["python"]["constraints_file"] == "requirements-release.txt"


def checker_name(name: str) -> str:
    return name.lower().replace("_", "-")


def _load_release_toolchain_checker():
    path = Path("scripts/check_release_toolchain.py")
    spec = importlib.util.spec_from_file_location("check_release_toolchain_script", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _load_make_release():
    path = Path("scripts/make_release.py")
    spec = importlib.util.spec_from_file_location("make_release_for_toolchain_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["make_release_for_toolchain_test"] = module
    spec.loader.exec_module(module)
    return module
