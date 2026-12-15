from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def test_windows_xp_legacy_candidate_workflow_passes_current_tree() -> None:
    checker = _load_checker()

    assert checker.main() == 0


def test_windows_xp_legacy_candidate_workflow_requires_both_architectures() -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/xp-legacy-candidate.yml").read_text(encoding="utf-8")
    workflow = workflow.replace("arch: [x86, x64]", "arch: [x64]")

    errors = checker.check_windows_xp_legacy_candidate_workflow(workflow)

    assert "legacy candidate workflow missing x86/x64 matrix: arch: [x86, x64]" in errors


def test_windows_xp_legacy_candidate_workflow_rejects_release_publish() -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/xp-legacy-candidate.yml").read_text(encoding="utf-8")
    workflow += "\n      - uses: softprops/action-gh-release@v2\n"

    errors = checker.check_windows_xp_legacy_candidate_workflow(workflow)

    assert "legacy candidate workflow must not publish a release or claim XP-host proof" in errors


def test_windows_xp_candidate_requires_tag_and_attempt_bound_artifacts() -> None:
    checker = _load_checker()
    workflow = checker.WORKFLOW_PATH.read_text(encoding="utf-8")
    workflow = workflow.replace('    tags:\n      - "v*"\n', "")
    workflow = workflow.replace("-${{ github.run_attempt }}", "")

    errors = checker.check_windows_xp_legacy_candidate_workflow(workflow)

    assert any("missing release tag trigger" in error for error in errors)
    assert any("missing attempt-scoped candidate name" in error for error in errors)
    assert any("missing attempt-scoped build evidence" in error for error in errors)


def test_signed_candidate_requires_protected_release_environment() -> None:
    checker = _load_checker()
    workflow = checker.WORKFLOW_PATH.read_text(encoding="utf-8").replace("    environment: release\n", "")

    errors = checker.check_windows_xp_legacy_candidate_workflow(workflow)

    assert any("missing protected release environment" in error for error in errors)


def test_signed_candidate_must_verify_the_archived_executable_before_upload() -> None:
    checker = _load_checker()
    workflow = checker.WORKFLOW_PATH.read_text(encoding="utf-8")
    assert not checker.check_windows_xp_legacy_candidate_workflow(workflow)
    for token in ('@SignatureArgs', ' and archived signature'):
        errors = checker.check_windows_xp_legacy_candidate_workflow(workflow.replace(token, "", 1))
        assert any("SignTool on the archived executable before upload" in error for error in errors)


def test_legacy_candidate_cancels_superseded_branches_and_preserves_tag_builds() -> None:
    checker = _load_checker()
    workflow = checker.WORKFLOW_PATH.read_text(encoding="utf-8")
    for replacement in ("true", "false"):
        changed = workflow.replace("cancel-in-progress: ${{ github.ref_type != 'tag' }}", f"cancel-in-progress: {replacement}")
        errors = checker.check_windows_xp_legacy_candidate_workflow(changed)
        assert any("missing superseded branch cancellation with signed tag protection" in error for error in errors)


@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        ("        default: false", "        default: true", "unsigned default signing input"),
        (
            "if: ${{ github.event_name != 'workflow_dispatch' || !inputs.sign }}",
            "if: ${{ github.ref_type != 'tag' }}",
            "default unsigned candidate job",
        ),
        (
            "if: ${{ github.event_name == 'workflow_dispatch' && inputs.sign }}",
            "if: ${{ github.event_name == 'push' && github.ref_type == 'tag' }}",
            "explicit signing job",
        ),
        (
            "if: ${{ github.ref_type == 'tag' || (github.event_name == 'workflow_dispatch' && inputs.sign) }}",
            "if: ${{ github.ref_type == 'tag' }}",
            "signed and tag source verification",
        ),
    ],
)
def test_xp_signing_stays_explicit(old, new, error) -> None:
    checker = _load_checker()
    workflow = checker.WORKFLOW_PATH.read_text(encoding="utf-8").replace(old, new)

    errors = checker.check_windows_xp_legacy_candidate_workflow(workflow)

    assert any(f"missing {error}" in message for message in errors)


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows file version resources")
def test_xp_builder_rejects_stale_managed_and_file_versions(tmp_path: Path) -> None:
    """Check metadata without launching unsigned executables or using a signing key."""
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework/v4.0.30319/csc.exe"
    shell = shutil.which("pwsh")
    if not compiler.is_file() or not shell:
        pytest.skip("requires the Windows XP builder's .NET compiler and PowerShell Core")
    template = Path("legacy/xp_host/RemoteOpsXpHost.template.cs").read_text(encoding="utf-8")
    assert '[assembly: TargetFramework(".NETFramework,Version=v4.0")]' in template
    source = template.replace("@VERSION@", "2.3.45")
    builder = Path("scripts/make_windows_xp_legacy.ps1")
    steps = builder.read_text(encoding="utf-8")
    assert steps.index("Assert-XpHostMetadata $HostExe $Version") < steps.index("Sign-XpExecutable $HostExe")
    for case, content in {
        "x86": source,
        "x64": source,
        "assembly": source.replace('AssemblyVersion("2.3.45.0")', 'AssemblyVersion("0.0.0.0")'),
        "file": source.replace('AssemblyFileVersion("2.3.45")', 'AssemblyFileVersion("2.3.44")'),
    }.items():
        root = tmp_path / case
        root.mkdir()
        (root / "host.cs").write_text(content, encoding="utf-8")
        arch = "x64" if case == "x64" else "x86"
        subprocess.run(
            [compiler, "/nologo", "/noconfig", "/target:exe", f"/platform:{arch}",
             "/reference:System.dll,System.Drawing.dll,System.Windows.Forms.dll",
             "/out:row-xp-host.exe", "host.cs"],
            cwd=root, check=True, timeout=60,
        )
    shutil.copyfile(builder, tmp_path / "builder.ps1")
    check = r"""
$ErrorActionPreference = "Stop"
$tokens = $errors = $null
$tree = [Management.Automation.Language.Parser]::ParseFile(
    (Resolve-Path ./builder.ps1).Path, [ref]$tokens, [ref]$errors)
if ($errors) { throw $errors }
$guard = $tree.Find({ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and
                      $n.Name -eq "Assert-XpHostMetadata" }, $false)
. ([scriptblock]::Create($guard.Extent.Text))
foreach ($case in "x86","x64","assembly","file") {
    $failure = ""
    try { Assert-XpHostMetadata (Resolve-Path "./$case/row-xp-host.exe").Path "2.3.45" }
    catch { $failure = $_.Exception.Message }
    if ($case -eq "assembly" -and $failure -match "assembly name or version") { continue }
    if ($case -eq "file" -and $failure -match "product metadata") { continue }
    if ($case -in "x86","x64" -and !$failure) { continue }
    throw "Unexpected metadata result for $case ($failure)"
}
"""
    subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", check], cwd=tmp_path, check=True, timeout=60)


def _load_checker():
    module_path = Path("scripts/check_windows_xp_legacy_candidate_workflow.py")
    spec = importlib.util.spec_from_file_location("check_windows_xp_legacy_candidate_workflow", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module
