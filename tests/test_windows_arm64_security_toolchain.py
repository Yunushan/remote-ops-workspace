from __future__ import annotations

import json
from pathlib import Path

import pytest


def test_windows_arm64_security_installer_uses_recorded_modern_toolchain() -> None:
    manifest = json.loads(Path("configs/release_toolchain.json").read_text(encoding="utf-8"))
    script = Path("scripts/install_windows_arm64_security.ps1").read_text(encoding="utf-8")
    openssl = next(
        row for row in manifest["native_toolchains"]["windows"] if row["name"] == "openssl"
    )
    cryptography = next(
        row for row in manifest["python_packages"] if row["name"] == "cryptography"
    )

    assert openssl["targets"] == ["windows-arm64"]
    assert openssl["linkage"] == "static"
    assert openssl["vcpkg_commit"] == "42e4e33e1505c9f47b58c21e0f557c1571b751ee"
    assert openssl["triplet"] == "arm64-windows-static-md"
    assert '[string]$OpenSsl.vcpkg_commit' in script
    assert '[string]$OpenSsl.triplet' in script
    assert 'OPENSSL_STATIC = "1"' in script
    assert 'OPENSSL_NO_VENDOR = "1"' in script
    assert "--no-build-isolation --no-binary=cryptography" in script
    assert "requirements-release.txt" in script
    assert "requirements-release-compat.txt" not in script
    assert "legacy-security" not in script
    assert "ExpectedCryptography" in script
    assert "ROW_EXPECTED_CRYPTOGRAPHY" in script
    assert "ROW_EXPECTED_OPENSSL" in script
    assert "os.environ['ROW_EXPECTED_CRYPTOGRAPHY']" in script
    assert '$Verify = @"' not in script
    assert str(cryptography["version"]) not in script
    assert 'python -I -u (Join-Path $PSScriptRoot "ci_install_windows_openssl.py") $Vcpkg $Triplet' in script
    assert 'if ($LASTEXITCODE -ne 0) { throw "ARM64 OpenSSL installation failed" }' in script


@pytest.mark.parametrize(("first", "second", "expected"), [
    ((0, False), None, 0),
    ((0, True), None, 0),
    ((11, False), None, 11),
    ((11, True), (0, False), 0),
    ((11, True), (24, True), 24),
])
def test_vcpkg_retry_keeps_exact_command_and_propagates_second_result(
    monkeypatch, first, second, expected,
) -> None:
    from scripts import ci_install_windows_openssl as installer

    triplet = "arm64-windows-static-md"
    overlay = Path("configs/vcpkg-triplets").resolve()
    command = [
        "vcpkg.exe", "install", f"openssl:{triplet}", "--clean-after-build",
        f"--overlay-triplets={overlay}",
    ]
    events = []
    answers = iter([first, second])

    def install(args):
        events.append(args.copy())
        return next(answers)

    monkeypatch.setattr(installer, "_install", install)
    monkeypatch.setattr(installer.time, "sleep", events.append)
    assert installer.install_openssl("vcpkg.exe", triplet) == expected
    assert events == ([command, 5, command] if second else [command])


def test_windows_arm64_overlay_builds_only_the_static_release_libraries() -> None:
    triplet = Path("configs/vcpkg-triplets/arm64-windows-static-md.cmake")
    settings = [
        line.strip() for line in triplet.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert settings == [
        "set(VCPKG_TARGET_ARCHITECTURE arm64)",
        "set(VCPKG_CRT_LINKAGE dynamic)",
        "set(VCPKG_LIBRARY_LINKAGE static)",
        "set(VCPKG_BUILD_TYPE release)",
    ]


@pytest.mark.parametrize("workflow", [
    "native-candidate-validation.yml", "versioned-unsigned-release.yml", "release.yml",
])
def test_windows_packaging_uses_the_same_arm64_overlay(workflow: str) -> None:
    steps = (Path(".github/workflows") / workflow).read_text(encoding="utf-8").splitlines()
    assert [line.strip() for line in steps if line.strip().startswith("& $Vcpkg install")] == [
        '& $Vcpkg install "openssl:arm64-windows-static-md" --clean-after-build '
        r'"--overlay-triplets=$env:GITHUB_WORKSPACE\configs\vcpkg-triplets"'
    ]


def test_vcpkg_only_recognizes_the_observed_tls_error_and_preserves_output(capsys) -> None:
    import sys

    from scripts import ci_install_windows_openssl as installer

    for message, should_retry in (
        ("error: curl operation failed with error code 35 (SSL connect error).", True),
        ("error: curl operation failed with error code 60 (SSL peer certificate error).", False),
        ("error: SHA512 hash mismatch", False),
        ("error: building openssl:arm64-windows-static-md failed with: BUILD_FAILED", False),
    ):
        child = [sys.executable, "-I", "-c", "import sys; print(sys.argv[1], file=sys.stderr); sys.exit(13)"]
        assert installer._install([*child, message]) == (13, should_retry)
        assert capsys.readouterr().out.strip() == message
