"""Keep the exact-tag unsigned download lane separate from production promotion."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "versioned-unsigned-release.yml"
ARCHIVE_INSPECTOR_PATH = ROOT / "scripts" / "install_native_archive_inspector.sh"
FROZEN_REF = "ref: ${{ needs.release-preflight.outputs.release_sha }}"
DOWNLOAD_ARCHIVES = {
    "source-and-python": "release-downloads-source-python",
    "windows-native": "release-downloads-windows-${{ matrix.arch }}",
    "macos-native": "release-downloads-macos-${{ matrix.arch }}",
    "linux-native": "release-downloads-linux-${{ matrix.arch }}",
}


def _active_text(workflow: str) -> str:
    return "\n".join(
        line for line in workflow.splitlines() if not line.lstrip().startswith("#")
    )


def _job_block(workflow: str, name: str) -> str:
    match = re.search(
        rf"(?ms)^  {re.escape(name)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)",
        workflow,
    )
    return match.group(1) if match else ""


def _step_block(job: str, name: str) -> str:
    match = re.search(
        rf"(?ms)^      - name: {re.escape(name)}\n(.*?)(?=^      - |\Z)",
        job,
    )
    return match.group(1) if match else ""


def _require_step(
    errors: list[str], job: str, name: str, snippets: tuple[str, ...]
) -> None:
    step = _step_block(job, name)
    if not step:
        errors.append(f"missing mandatory step: {name}")
        return
    if re.search(r"(?m)^        (?:if|continue-on-error):", step):
        errors.append(f"mandatory step must not be conditional or ignored: {name}")
    for snippet in snippets:
        if snippet not in step:
            errors.append(f"{name} missing {snippet}")


def check_native_archive_inspector(script: str | None = None) -> list[str]:
    active = _active_text(script if script is not None else ARCHIVE_INSPECTOR_PATH.read_text(encoding="utf-8"))
    snippets = (
        "set -euo pipefail",
        "source /etc/os-release",
        'bash scripts/install_ci_ubuntu_packages.sh "${archive_dependencies[@]}" squashfs-tools rpm2cpio cpio msitools',
        "archive_dependencies=(p7zip-full libboost-system-dev)",
        '[[ "${VERSION_ID:-}" == 26.04 ]]',
        "archive_dependencies=(7zip)",
        "cmake_options=(-DCMAKE_POLICY_VERSION_MINIMUM=3.5)",
        "sed -i '/^[[:space:]]*system$/d'",
        '-DUSE_LTO=OFF "${cmake_options[@]}"',
        "https://codeload.github.com/dscho/innoextract/legacy.tar.gz/376a13e7c41cc5528b6088d0dd16ec1b323a8d37",
        "16d7dd7bb68d6e4f8e3574d76ebdd9d153b83aa7941b4887615007349c8d0ede",
        "sha256sum --check --strict",
        'cmake --build "$inspector_source/build" --parallel 2',
        'sudo install -m 755 "$inspector_source/build/innoextract" /usr/local/bin/innoextract',
    )
    return [f"native archive inspector missing {snippet}" for snippet in snippets if snippet not in active]


def check_versioned_unsigned_release_workflow(workflow: str | None = None) -> list[str]:
    """Validate the release boundary and complete unsigned asset path."""
    raw = workflow if workflow is not None else WORKFLOW_PATH.read_text(encoding="utf-8")
    text = _active_text(raw)
    errors = check_native_archive_inspector()

    event = re.search(r"(?ms)^on:\n(.*?)(?=^[A-Za-z][^:\n]*:\n|\Z)", text)
    if not event or not re.fullmatch(r"\s*workflow_dispatch:\s*", event.group(1)):
        errors.append("versioned unsigned publication must use workflow_dispatch only")
    for snippet, label in {
        "name: versioned-unsigned-release": "dedicated workflow identity",
        'ROW_REQUIRE_RELEASE_SIGNING: "0"': "explicit unsigned build setting",
        "RELEASE_TAG: ${{ github.ref_name }}": "exact dispatch-ref tag binding",
        "contents: read": "read-only default token permissions",
    }.items():
        if snippet not in text:
            errors.append(f"missing {label}: {snippet}")
    for forbidden in (
        "secrets.ROW_WINDOWS_",
        "secrets.ROW_MACOS_",
        "environment: release-compliance-review",
        "--channel production-signed",
        "--native-release-channel production-signed",
        "--require-platform-goal-targets",
        "--require-mobaxterm-parity-complete",
        "check_release_license_compliance.py",
        "check_release_provenance.py",
    ):
        if forbidden in text:
            errors.append(f"unsigned preview must not claim production certification: {forbidden}")

    preflight = _job_block(text, "release-preflight")
    if not preflight:
        errors.append("missing release-preflight job")
    else:
        _require_step(
            errors,
            preflight,
            "Bind exact tag and main source",
            (
                'test "$GITHUB_EVENT_NAME" = "workflow_dispatch"',
                'test "$GITHUB_RUN_ATTEMPT" = "1"',
                'test "$GITHUB_REF_TYPE" = "tag"',
                'test "$GITHUB_REF" = "refs/tags/$RELEASE_TAG"',
                "^v[0-9]+\\.[0-9]+\\.[0-9]+$",
                'test "$GITHUB_SHA" = "$release_sha"',
                'git merge-base --is-ancestor "$release_sha"',
            ),
        )
        _require_step(
            errors,
            preflight,
            "Require tagged preview redistribution materials before builds",
            ("check_preview_redistribution.py", "--preflight",
             "--evidence-dir redistribution-evidence", '--tag "$RELEASE_TAG"',
             '--sha "$RELEASE_SHA"'),
        )
        _require_step(
            errors,
            preflight,
            "Require version and verified release source",
            (
                'check_release_version.py --release-tag "$RELEASE_TAG"',
                'check_release_maturity.py --release-tag "$RELEASE_TAG"',
                "check_repository_cleanup.py --require-clean",
                'verify.py --quick --no-cli-smoke --release-tag "$RELEASE_TAG"',
            ),
        )
        source_step = _step_block(preflight, "Require version and verified release source")
        clean_before_position = source_step.find("check_repository_cleanup.py --require-clean")
        verify_position = source_step.find("verify.py --quick --no-cli-smoke")
        clean_after_position = source_step.rfind("check_repository_cleanup.py --require-clean")
        if (
            clean_before_position < 0
            or verify_position < 0
            or clean_before_position >= verify_position
            or clean_after_position <= verify_position
        ):
            errors.append("release checkout must be clean before and after quick verification")
        _require_step(
            errors,
            preflight,
            "Require exact-SHA Python 3.15 and Windows CI evidence",
            (
                "check_python315_ci_evidence.py",
                '--branch "$DEFAULT_BRANCH"',
                '--sha "$RELEASE_SHA"',
            ),
        )
        material_position = preflight.find("      - name: Require tagged preview redistribution materials before builds\n")
        verify_position = preflight.find("      - name: Require version and verified release source\n")
        if material_position < 0 or verify_position < 0 or material_position >= verify_position:
            errors.append("preview redistribution materials must be checked before build verification")

    build_jobs = {
        "source-and-python": (
            "scripts/make_release.py",
            "--source-assets-only",
            "Smoke-test installed source Python wheel",
            "Smoke-test installed source distribution",
            "Smoke-test installed portable source bundle",
            "path: dist/*",
        ),
        "windows-native": (
            "scripts\\make_windows_native.ps1",
            "scripts\\smoke_windows_native.ps1",
            "- arch: x86",
            "- arch: x64",
            "- arch: arm64",
            "path: native-dist/windows/*",
        ),
        "macos-native": (
            "scripts/make_macos_native.sh",
            "scripts/smoke_macos_native.sh",
            "- arch: x64",
            "- arch: arm64",
            "path: native-dist/macos/*",
        ),
        "linux-native": (
            "scripts/make_linux_native.sh",
            "scripts/smoke_linux_native.sh",
            "- arch: x86_64\n            runner: ubuntu-24.04\n",
            "- arch: aarch64\n            runner: ubuntu-24.04-arm\n",
            "runs-on: ${{ matrix.runner }}",
            "path: native-dist/linux/*",
        ),
    }
    download_artifact_names = re.findall(r"(?m)^          name: (release-downloads-.+)$", text)
    if sorted(download_artifact_names) != sorted(DOWNLOAD_ARCHIVES.values()):
        errors.append("release-downloads artifacts must contain only the four publishable build families")
    for name, required in build_jobs.items():
        block = _job_block(text, name)
        if not block:
            errors.append(f"missing full-download build job: {name}")
            continue
        for snippet in (
            "needs: release-preflight",
            FROZEN_REF,
            "persist-credentials: false",
            f"name: {DOWNLOAD_ARCHIVES[name]}",
            *required,
        ):
            if snippet not in block:
                errors.append(f"{name} missing {snippet}")
        if "continue-on-error:" in block:
            errors.append(f"{name} must not ignore build or smoke failures")

    windows = _job_block(text, "windows-native")
    if windows:
        _require_step(
            errors, windows, "Install Windows installer toolchains",
            ("innosetup --version=6.7.1", "function Get-InnoCompilerVersion",
             '& $InnoCompiler /O- "/O$InnoProbeDirectory" $InnoProbe', "Output=no",
             "$InnoProbeExit -ne 0", "$InnoVersionLines.Count -ne 1",
             "^Compiler engine version: Inno Setup ([0-9]+\\.[0-9]+\\.[0-9]+)\\r?$",
             "$InnoVersion = Get-InnoCompilerVersion",
             'if ($InnoVersion -ne "6.7.1") { throw', "$env:GITHUB_PATH"),
        )

    source = _job_block(text, "source-and-python")
    if source:
        for name in (
            "Smoke-test installed source Python wheel",
            "Smoke-test installed Web/PWA wheel",
            "Smoke-test installed source distribution",
            "Smoke-test installed portable source bundle",
        ):
            _require_step(errors, source, name, ())
    for job_name, step_name, command in (
        ("windows-native", "Run Windows native installer smoke tests", "scripts\\smoke_windows_native.ps1"),
        ("macos-native", "Run macOS native installer smoke tests", "scripts/smoke_macos_native.sh"),
        ("linux-native", "Run Linux native installer smoke tests", "scripts/smoke_linux_native.sh"),
    ):
        block = _job_block(text, job_name)
        if block:
            _require_step(errors, block, step_name, (command,))
    for job_name, target, label in (
        ("windows-native", "windows-${{ matrix.arch }}", "Windows"),
        ("macos-native", "macos-${{ matrix.arch }}", "macOS"),
        ("linux-native", "linux-${{ matrix.arch }}", "Linux"),
    ):
        block = _job_block(text, job_name)
        if block:
            _require_step(
                errors, block, f"Capture exact {label} redistribution inventory",
                ("check_preview_redistribution.py", f'--capture-target "{target}"',
                 "--assets-dir native-dist/", "--tag \"$RELEASE_TAG\"", "--report"),
            )
            if f"name: preview-license-{target}" not in block:
                errors.append(f"{job_name} must upload separate builder inventory")

    publish = _job_block(text, "publish-unsigned-preview")
    if not publish:
        errors.append("missing publish-unsigned-preview job")
    else:
        for name in ("release-preflight", *build_jobs):
            if re.search(rf"(?m)^      - {re.escape(name)}$", publish) is None:
                errors.append(f"publish-unsigned-preview must depend on {name}")
        download_patterns = re.findall(r"(?m)^          pattern: (.+)$", publish)
        if sorted(download_patterns) != ["preview-license-*", "release-downloads-*"]:
            errors.append("publisher must download only preview-license-* and release-downloads-*")
        for snippet in (
            FROZEN_REF,
            "contents: write",
            "actions/download-artifact@",
            "pattern: release-downloads-*",
            "pattern: preview-license-*",
            "merge-multiple: true",
            "--native-release-channel unsigned-preview",
            "check_preview_redistribution.py",
            "--channel unsigned-preview",
            "check_release_remote_preconditions.py namespace",
            "actions/attest@",
            "UNSIGNED PREVIEW",
            "prerelease: true",
            "check_published_release_notes.py",
        ):
            if snippet not in publish:
                errors.append(f"publish-unsigned-preview missing {snippet}")
        _require_step(
            errors, publish, "Verify exact-tag unsigned asset attestations",
            (
                "set -euo pipefail",
                "shopt -s nullglob",
                "assets=(release-assets/*)",
                'test "${#assets[@]}" -gt 0',
                "printf '%s\\0' \"${assets[@]}\" |",
                "xargs -0 -r -P 4 -I '{}' gh attestation verify '{}'",
                '--repo "$GITHUB_REPOSITORY"',
                '--signer-workflow "$GITHUB_REPOSITORY/.github/workflows/versioned-unsigned-release.yml"',
                '--source-digest "$RELEASE_SHA"',
                '--source-ref "refs/tags/$RELEASE_TAG"',
                "--predicate-type https://slsa.dev/provenance/v1",
                "--deny-self-hosted-runners",
            ),
        )
        validation = _step_block(publish, "Validate complete unsigned release asset inventory")
        if not validation:
            errors.append("missing mandatory step: Validate complete unsigned release asset inventory")
        else:
            if "check_release_publish_assets.py" not in validation:
                errors.append("full unsigned asset validation command missing")
            if "--source-assets-only" in validation:
                errors.append("final unsigned asset validation must include native downloads")
            if "--native-release-channel unsigned-preview" not in validation:
                errors.append("final unsigned asset validation must verify unsigned native metadata")
            if re.search(r"(?m)^        (?:if|continue-on-error):", validation):
                errors.append("full unsigned asset validation must be mandatory")
        required_steps = (
            "Validate complete unsigned release asset inventory",
            "Install native archive inspector",
            "Require exact-artifact preview redistribution evidence",
            "Generate explicit unsigned release notes",
            "Require unused release namespace including drafts",
            "Attest every unsigned release asset",
            "Verify exact-tag unsigned asset attestations",
            "Create new unsigned draft by numeric API identity",
            "Upload every unsigned asset to the new numeric draft",
            "Verify complete numeric unsigned draft inventory",
            "Re-resolve exact tag before publication",
            "Publish verified unsigned draft by numeric ID once",
            "Verify published unsigned release notes",
            "Verify final numeric release and exact asset bytes",
        )
        positions = [publish.find(f"      - name: {name}\n") for name in required_steps]
        for name, position in zip(required_steps, positions, strict=True):
            if position < 0:
                errors.append(f"publish-unsigned-preview missing mandatory step: {name}")
        if all(position >= 0 for position in positions) and positions != sorted(positions):
            errors.append("unsigned publication must validate, attest, verify draft bytes, then publish")
        report = _step_block(publish, "Report the release ID after failure")
        report_requirements = (
            "failure() && steps.create-draft.outputs.release-id != ''",
            "RELEASE_ID: ${{ steps.create-draft.outputs.release-id }}",
            'Inspect release $RELEASE_ID ($RELEASE_TAG)',
        )
        if not all(token in report for token in report_requirements):
            errors.append("unsigned publication must report the captured release ID after failure")
        if "--method DELETE" in publish or "gh release delete" in publish:
            errors.append("unsigned publication must preserve releases after failure")
        _require_step(
            errors, publish, "Install native archive inspector",
            ("run: bash scripts/install_native_archive_inspector.sh",),
        )
        if "runs-on: ubuntu-26.04" not in publish:
            errors.append("archive inspector requires the pinned Ubuntu 26.04 RPM reader")
        redistribution = _step_block(publish, "Require exact-artifact preview redistribution evidence")
        if redistribution:
            for snippet in (
                "python scripts/check_preview_redistribution.py",
                "--assets-dir release-assets",
                "--evidence-dir redistribution-evidence",
                "--inventory-dir preview-license-inventory",
                '--tag "$RELEASE_TAG"',
                '--sha "$RELEASE_SHA"',
                '--repository "$GITHUB_REPOSITORY"',
                "--report",
            ):
                if snippet not in redistribution:
                    errors.append(f"preview redistribution gate missing {snippet}")
        for name in required_steps:
            step = _step_block(publish, name)
            if step and re.search(r"(?m)^        (?:if|continue-on-error):", step):
                errors.append(f"mandatory publish step must not be conditional or ignored: {name}")
        for snippet in (
            "gh api --method POST",
            "gh api --method PATCH",
            "--field draft=false",
            "--field prerelease=true",
            'assert len(assets) == len(expected)',
            'assert (asset["size"], asset["digest"]) == expected[name]',
            "--source-ref \"refs/tags/$RELEASE_TAG\"",
        ):
            if snippet not in publish:
                errors.append(f"unsigned draft transaction missing {snippet}")
        if "continue-on-error:" in publish:
            errors.append("publish-unsigned-preview must not ignore publication checks")

    return errors


def main() -> int:
    try:
        errors = check_versioned_unsigned_release_workflow()
    except OSError as exc:
        errors = [f"could not read workflow: {exc}"]
    if errors:
        for error in errors:
            print(f"versioned unsigned release workflow: {error}", file=sys.stderr)
        return 1
    print("versioned unsigned release workflow policy passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
