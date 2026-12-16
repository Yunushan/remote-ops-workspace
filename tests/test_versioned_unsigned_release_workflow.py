from __future__ import annotations

import importlib.util
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "versioned-unsigned-release.yml"


def checker():
    path = ROOT / "scripts" / "check_versioned_unsigned_release_workflow.py"
    spec = importlib.util.spec_from_file_location("check_versioned_unsigned_release_workflow", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_exact_tag_unsigned_preview_contract_passes() -> None:
    assert checker().check_versioned_unsigned_release_workflow(workflow()) == []


@pytest.mark.skipif(sys.platform != "linux", reason="The publishing job runs on Ubuntu with GNU xargs")
def test_attestation_batch_checks_every_file_and_blocks_on_any_failure(tmp_path: Path) -> None:
    policy = checker()
    job = policy._job_block(workflow(), "publish-unsigned-preview")
    step = policy._step_block(job, "Verify exact-tag unsigned asset attestations")
    script = textwrap.dedent(step.split("        run: |\n", 1)[1])
    assets = tmp_path / "release-assets"
    assets.mkdir()
    # Restrict PATH to the wrapper and xargs. Never invoke the real GitHub CLI.
    wrapper = tmp_path / "gh"
    wrapper.write_text(
        "#!/bin/sh\nset -euC\n"
        'printf "%s\\n" "$@" > "calls/${3##*/}"\n'
        'test "$3" != "$FAIL_ASSET"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o700)
    (tmp_path / "xargs").symlink_to("/usr/bin/xargs")
    repo = "example/release-test"
    sha = "a" * 40

    def run(fail_asset: str) -> int:
        result = subprocess.run(
            ["/bin/bash", "-c", script + "\necho verified"],
            cwd=tmp_path,
            env={
                "PATH": str(tmp_path),
                "GITHUB_REPOSITORY": repo,
                "RELEASE_SHA": sha,
                "RELEASE_TAG": "v1.2.3",
                "FAIL_ASSET": fail_asset,
            },
            capture_output=True,
            timeout=15,
        )
        assert (result.stdout.strip() == b"verified") == (result.returncode == 0)
        return result.returncode

    calls = tmp_path / "calls"
    calls.mkdir()
    assert run("") != 0
    assert not list(calls.iterdir())
    names = [f"bundle {i}.zip" for i in range(9)]
    for name in names:
        (assets / name).touch()
    for failed in ("", "release-assets/bundle 3.zip"):
        assert (run(failed) == 0) == (not failed)
        assert sorted(path.name for path in calls.iterdir()) == names
        for name in names:
            record = calls / name
            assert record.read_text(encoding="utf-8").splitlines() == [
                "attestation", "verify", f"release-assets/{name}",
                "--repo", repo,
                "--signer-workflow", f"{repo}/.github/workflows/versioned-unsigned-release.yml",
                "--source-digest", sha,
                "--source-ref", "refs/tags/v1.2.3",
                "--predicate-type", "https://slsa.dev/provenance/v1",
                "--deny-self-hosted-runners",
                "--format", "json",
            ]
            record.unlink()


def test_unsigned_publication_rejects_automatic_release_deletion() -> None:
    changed = workflow() + '          gh api --method DELETE "repos/$GITHUB_REPOSITORY/releases/$RELEASE_ID"\n'
    errors = checker().check_versioned_unsigned_release_workflow(changed)
    assert "unsigned publication must preserve releases after failure" in errors


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ('test "$GITHUB_REF" = "refs/tags/$RELEASE_TAG"', 'echo "$GITHUB_REF"', "exact tag"),
        ('test "$GITHUB_RUN_ATTEMPT" = "1"', 'echo "$GITHUB_RUN_ATTEMPT"', "RUN_ATTEMPT"),
        ('--sha "$RELEASE_SHA"', '--sha "$GITHUB_REF_NAME"', "--sha"),
        ('--native-release-channel unsigned-preview', '--source-assets-only', "native"),
        ('--evidence-dir redistribution-evidence', '--evidence-dir nonexistent', "redistribution"),
        ("prerelease: true", "prerelease: false", "prerelease"),
        ("--deny-self-hosted-runners", "", "Verify exact-tag unsigned asset attestations"),
        ("xargs -0 -r -P 4", "xargs -0 -r -P 0", "Verify exact-tag unsigned asset attestations"),
        ("pattern: release-downloads-*", "pattern: release-*", "pattern: release-downloads-*"),
    ],
)
def test_release_boundary_rejects_removed_guards(old: str, new: str, expected: str) -> None:
    source = workflow()
    assert old in source
    errors = checker().check_versioned_unsigned_release_workflow(source.replace(old, new, 1))
    assert any(expected in error for error in errors), errors


def test_release_boundary_requires_clean_checkout_before_and_after_verification() -> None:
    source = workflow()
    clean_gate = "          python scripts/check_repository_cleanup.py --require-clean\n"
    quick_verify = '          python scripts/verify.py --quick --no-cli-smoke --release-tag "$RELEASE_TAG"\n'
    assert source.count(clean_gate) == 2
    assert source.index(clean_gate) < source.index(quick_verify) < source.rindex(clean_gate)

    missing_precheck = source.replace(clean_gate + quick_verify, quick_verify + clean_gate, 1)
    errors = checker().check_versioned_unsigned_release_workflow(missing_precheck)
    assert any("clean before and after quick verification" in error for error in errors)

    before_last_check, after_last_check = source.rsplit(clean_gate, 1)
    missing_postcheck = before_last_check + after_last_check
    errors = checker().check_versioned_unsigned_release_workflow(missing_postcheck)
    assert any("clean before and after quick verification" in error for error in errors)


def test_release_boundary_rejects_automatic_tag_publication() -> None:
    source = workflow().replace("on:\n  workflow_dispatch:\n", 'on:\n  push:\n    tags: ["v*"]\n', 1)
    assert any(
        "workflow_dispatch only" in error
        for error in checker().check_versioned_unsigned_release_workflow(source)
    )


def test_release_boundary_rejects_missing_native_build_dependency() -> None:
    source = workflow()
    publish_start = source.index("  publish-unsigned-preview:\n")
    before, publish = source[:publish_start], source[publish_start:]
    assert "      - macos-native\n" in publish
    publish = publish.replace("      - macos-native\n", "", 1)
    errors = checker().check_versioned_unsigned_release_workflow(before + publish)
    assert any("must depend on macos-native" in error for error in errors)


def test_release_boundary_excludes_gui_diagnostics_from_publishable_downloads() -> None:
    source = workflow().replace("name: release-windows-gui-smoke-", "name: release-downloads-windows-gui-smoke-", 1)
    errors = checker().check_versioned_unsigned_release_workflow(source)
    assert any("only the four publishable build families" in error for error in errors)


def test_release_boundary_rejects_production_signing_claim() -> None:
    source = workflow().replace("--channel unsigned-preview", "--channel production-signed", 1)
    errors = checker().check_versioned_unsigned_release_workflow(source)
    assert any("production certification" in error for error in errors)


def test_release_boundary_rejects_ignored_asset_validator() -> None:
    source = workflow().replace(
        "      - name: Validate complete unsigned release asset inventory\n",
        "      - name: Validate complete unsigned release asset inventory\n        continue-on-error: true\n",
        1,
    )
    errors = checker().check_versioned_unsigned_release_workflow(source)
    assert any("ignore publication checks" in error for error in errors)


def test_release_boundary_rejects_ignored_redistribution_gate() -> None:
    source = workflow().replace(
        "      - name: Require exact-artifact preview redistribution evidence\n",
        "      - name: Require exact-artifact preview redistribution evidence\n        continue-on-error: true\n",
        1,
    )
    errors = checker().check_versioned_unsigned_release_workflow(source)
    assert any("ignore publication checks" in error for error in errors)


def test_release_boundary_rejects_missing_early_evidence_preflight() -> None:
    source = workflow().replace(
        "      - name: Require tagged preview redistribution materials before builds\n",
        "      - name: Skipped redistribution evidence\n",
        1,
    )
    errors = checker().check_versioned_unsigned_release_workflow(source)
    assert any("before builds" in error for error in errors)


def test_linux_downloads_keep_the_pinned_builder_baseline() -> None:
    source = workflow()
    pinned = "- arch: x86_64\n            runner: ubuntu-24.04"
    assert pinned in source
    changed = source.replace(pinned, "- arch: x86_64\n            runner: ubuntu-latest", 1)
    errors = checker().check_versioned_unsigned_release_workflow(changed)
    assert any("linux-native missing" in error and "runner: ubuntu-24.04" in error for error in errors)


def test_release_boundary_rejects_late_redistribution_gate() -> None:
    source = workflow()
    marker = "      - name: Require exact-artifact preview redistribution evidence\n"
    start = source.index(marker)
    end = source.index("      - uses: actions/upload-artifact@", start)
    step = source[start:end]
    changed = source[:start] + source[end:]
    draft = "      - name: Create new unsigned draft by numeric API identity\n"
    changed = changed.replace(draft, step + draft, 1)
    errors = checker().check_versioned_unsigned_release_workflow(changed)
    assert any("validate, attest" in error for error in errors)


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("innosetup --version=6.7.1", "innosetup --version=6.3.3", "installer toolchains"),
        ('if ($InnoVersion -ne "6.7.1") { throw', 'if ($false) { throw', "installer toolchains"),
        ("$InnoProbeExit -ne 0", "$false", "installer toolchains"),
        ("$InnoVersionLines.Count -ne 1", "$false", "installer toolchains"),
        ('& $InnoCompiler /O- "/O$InnoProbeDirectory" $InnoProbe', "& $InnoCompiler /?", "installer toolchains"),
        ("bash scripts/install_native_archive_inspector.sh", "echo omitted", "archive inspector"),
        ("runs-on: ubuntu-26.04\n    timeout-minutes: 90", "runs-on: ubuntu-24.04\n    timeout-minutes: 90", "pinned Ubuntu"),
    ],
)
def test_installer_audit_requires_compatible_pinned_tools(old: str, new: str, expected: str) -> None:
    source = workflow()
    assert old in source
    errors = checker().check_versioned_unsigned_release_workflow(source.replace(old, new, 1))
    assert any(expected in error for error in errors), errors


@pytest.mark.parametrize(
    "snippet",
    [
        "cpio msitools",
        "archive_dependencies=(7zip)",
        "cmake_options=(-DCMAKE_POLICY_VERSION_MINIMUM=3.5)",
        "sha256sum --check --strict",
        "16d7dd7bb68d6e4f8e3574d76ebdd9d153b83aa7941b4887615007349c8d0ede",
    ],
)
def test_shared_archive_inspector_requires_reviewed_toolchain(snippet: str) -> None:
    policy = checker()
    source = policy.ARCHIVE_INSPECTOR_PATH.read_text(encoding="utf-8")
    assert snippet in source
    assert any(snippet in error for error in policy.check_native_archive_inspector(source.replace(snippet, "")))
