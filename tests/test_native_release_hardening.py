import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def test_native_release_hardening_checker_passes_current_tree() -> None:
    checker = _load_checker()

    assert checker.main() == 0


def test_native_hardening_checker_tracks_native_jobs() -> None:
    checker = _load_checker()

    assert checker.WORKFLOW_NATIVE_JOBS == ("windows-native", "macos-native", "linux-native")
    assert set(checker.NATIVE_SCRIPTS) == {"windows", "macos", "linux"}


def test_native_checksum_patterns_are_documented_in_scripts() -> None:
    checker = _load_checker()

    for platform, pattern in checker.CHECKSUM_PATTERNS.items():
        text = checker.NATIVE_SCRIPTS[platform].read_text(encoding="utf-8")
        assert pattern in text


def test_native_hardening_rejects_unverified_path_appimagetool() -> None:
    checker = _load_checker()
    script = Path("scripts/make_linux_native.sh").read_text(encoding="utf-8")
    script += "\ncommand -v appimagetool\n"

    errors = checker.check_linux_appimagetool_download(script)

    assert "make_linux_native.sh must not execute an unverified PATH appimagetool" in errors


@pytest.mark.parametrize("absolute", [False, True])
def test_linux_native_build_resolves_artifact_directory(tmp_path: Path, absolute: bool) -> None:
    if sys.platform != "linux" or not all(shutil.which(tool) for tool in ("bash", "file")):
        pytest.skip("Linux native packaging tools are unavailable")

    checkout = tmp_path / "checkout"
    scripts = checkout / "scripts"
    scripts.mkdir(parents=True)
    script = scripts / "make_linux_native.sh"
    shutil.copyfile(Path("scripts/make_linux_native.sh"), script)
    python = tmp_path / "python-stub"
    python.write_text(
        '#!/bin/sh\ncase "$1" in\n'
        "-) echo 1.2.3 ;;\n"
        "-c) echo 1704067200 ;;\n"
        "-m) echo 'Reached PyInstaller' >&2; exit 97 ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    python.chmod(0o755)
    dist = (tmp_path if absolute else checkout) / "release output"
    result = subprocess.run(
        ["bash", str(script)],
        cwd=tmp_path,
        env={"PATH": os.environ["PATH"], "PYTHON_BIN": str(python),
             "DIST": str(dist if absolute else dist.relative_to(checkout))},
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )

    assert result.returncode == 97, result.stderr
    assert result.stderr.strip() == "Reached PyInstaller"
    assert dist.is_dir()


def test_native_pyinstaller_entrypoints_use_launchers() -> None:
    checker = _load_checker()

    assert checker.check_pyinstaller_launchers() == []
    for platform in ("windows", "linux"):
        text = checker.NATIVE_SCRIPTS[platform].read_text(encoding="utf-8")
        assert "row_launcher.py" in text
        assert "__main__.py" not in text
    macos = checker.NATIVE_SCRIPTS["macos"].read_text(encoding="utf-8")
    assert "sys.argv[1:]" in macos
    assert 'main(arguments or ["gui"])' in macos


def test_native_pyinstaller_builds_collect_runtime_configuration_and_assets() -> None:
    checker = _load_checker()

    assert checker.check_pyinstaller_launchers() == []
    for platform, path in checker.NATIVE_SCRIPTS.items():
        text = path.read_text(encoding="utf-8")
        required_count = 2 if platform == "windows" else 1
        assert text.count("--collect-data remote_ops_workspace") >= required_count
        config_source = (
            "$Root\\configs;remote_ops_workspace/configs"
            if platform == "windows"
            else "$ROOT/configs:remote_ops_workspace/configs"
        )
        web_source = (
            "$Root\\apps\\web;remote_ops_workspace/web"
            if platform == "windows"
            else "$ROOT/apps/web:remote_ops_workspace/web"
        )
        assert text.count(config_source) >= required_count
        assert text.count(web_source) >= required_count


def test_native_workflow_uploads_fail_if_assets_missing() -> None:
    checker = _load_checker()

    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    for job in checker.WORKFLOW_NATIVE_JOBS:
        block = checker.workflow_job_block(workflow, job)
        assert "if-no-files-found: error" in block
        assert "persist-credentials: false" in block


def test_native_workflow_allows_only_explicit_unsigned_preview_publish() -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")

    assert checker.check_signing_readiness_gate(workflow) == []


def test_native_workflow_requires_fail_closed_windows_signing() -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8").replace(
        'throw "Production candidate Windows builds require protected release signing"',
        'Write-Warning "signing skipped"',
        1,
    )

    errors = checker.check_signing_readiness_gate(workflow)

    assert "windows-native must fail closed when release signing is unavailable" in errors


def test_signed_candidate_dispatch_must_fail_when_signing_is_incomplete() -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    prefix, condition, signing = workflow.partition('          if [[ "$signed_native_ready" != true ]]; then\n')
    refusal = "            exit 1\n          fi"
    bypassed = prefix + condition + signing.replace(refusal, "            :\n          fi", 1)
    message = "release-preflight must fail a signed candidate dispatch when signing is unavailable"
    assert message not in checker.check_signing_readiness_gate(workflow)
    assert message in checker.check_signing_readiness_gate(bypassed)


@pytest.mark.parametrize("target", ["windows", "macos"])
def test_production_preflight_requires_offline_signing_input_validation(target) -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    bypassed = workflow.replace(f"python -I scripts/check_release_signing_inputs.py {target}", "true", 1)
    assert (f"release-preflight must validate {target} signing inputs before marking them ready"
            in checker.check_signing_readiness_gate(bypassed))


def test_windows_production_smoke_requires_signed_installers() -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    errors = checker.check_signing_readiness_gate(workflow.replace(" -RequireReleaseSigning", "", 1))
    assert "windows-native must reverify the signed installers before running smoke tests" in errors



@pytest.mark.parametrize(("platform", "label"), [("windows", "Windows"), ("macos", "macOS")])
def test_signed_build_requires_gui_archive_check_before_evidence_upload(platform, label) -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    assert checker.check_release_gui_archive_steps(workflow) == []
    job = checker.workflow_job_block(workflow, f"{platform}-native")
    verify = checker.workflow_step_block(job, f"name: Verify {label} frozen GUI module inventory")
    ignored = verify.replace("        run:", "        continue-on-error: true\n        run:")
    errors = checker.check_release_gui_archive_steps(workflow.replace(verify, ignored, 1))
    assert f"{platform}-native must require the frozen GUI archive check after installer smoke" in errors

@pytest.mark.parametrize("change", ["remove", "skip", "ignore-failure", "missing-secret", "after-python"])
@pytest.mark.parametrize(("target", "step_label", "command"), [
    ("windows", "Windows", r".\scripts\sign_windows_artifact.ps1 -Rehearse"),
    ("macos", "macOS", "bash scripts/with_macos_release_signing.sh --rehearse"),
])
def test_signing_rehearsal_is_mandatory_before_build_setup(change: str, target: str, step_label: str, command: str) -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    job = checker.workflow_job_block(workflow, f"{target}-native")
    rehearsal = checker.workflow_step_block(job, f"name: Rehearse {step_label} signing on the release runner")
    run_line = f"        run: {command}\n"
    if change == "remove":
        replacement = job.replace(rehearsal, "", 1)
    elif change == "after-python":
        setup_python = checker.workflow_step_block(job, "uses: actions/setup-python@")
        replacement = job.replace(rehearsal + setup_python, setup_python + rehearsal, 1)
    else:
        changed_step = {
            "skip": rehearsal.replace(run_line, "        if: false\n" + run_line),
            "ignore-failure": rehearsal.replace(run_line, "        continue-on-error: true\n" + run_line),
            "missing-secret": rehearsal.replace(f"secrets.ROW_{target.upper()}_CERTIFICATE_PASSWORD", "secrets.FIXTURE"),
        }[change]
        replacement = job.replace(rehearsal, changed_step, 1)
    assert replacement != job
    errors = checker.check_signing_readiness_gate(workflow.replace(job, replacement, 1))
    assert f"{target}-native must require the native signing rehearsal before build setup" in errors


def test_macos_production_smoke_requires_signed_and_notarized_installers() -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    errors = checker.check_signing_readiness_gate(workflow.replace(" --require-release-signing", "", 1))
    assert "macos-native must reverify final signatures and stapled tickets before smoke tests" in errors


def test_release_smoke_must_not_receive_windows_signing_password() -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    workflow = workflow.replace(
        "      - name: Run Windows native installer smoke tests\n",
        "      - name: Run Windows native installer smoke tests\n"
        "        env:\n"
        "          ROW_WINDOWS_CERTIFICATE_PASSWORD: ${{ secrets.ROW_WINDOWS_CERTIFICATE_PASSWORD }}\n",
        1,
    )

    assert ("windows-native signing credentials must be scoped to its rehearsal and build steps"
            in checker.check_signing_readiness_gate(workflow))


def test_release_rejects_macos_notarization_outside_temporary_keychain() -> None:
    checker = _load_checker()
    script = Path("scripts/with_macos_release_signing.sh").read_text(encoding="utf-8")
    changed = script.replace('store-credentials "$profile" --keychain "$keychain"', 'store-credentials "$profile"', 1)
    assert changed != script
    assert checker.check_macos_signing_wrapper(changed) == [
        'macOS signing wrapper missing temporary keychain boundary: store-credentials "$profile" --keychain "$keychain"',
    ]


def test_native_workflow_rejects_candidate_job_without_readiness_gate() -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    publish = checker.workflow_job_block(workflow, "windows-native")
    assert publish
    workflow = workflow.replace(
        publish,
        publish.replace(
            "    if: ${{ needs.release-preflight.outputs.candidate_build_ready == 'true' }}\n",
            "",
            1,
        ),
        1,
    )

    errors = checker.check_signing_readiness_gate(workflow)

    assert "windows-native must require signed production candidate readiness" in errors


def test_native_workflow_rejects_checkout_credentials_outside_checkout_step() -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    block = checker.workflow_job_block(workflow, "windows-native")
    assert block
    mutated = block.replace("          persist-credentials: false\n", "", 1).replace(
        "      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0\n",
        "      - name: Misleading checkout credential setting\n"
        "        run: echo persist\n"
        "        env:\n"
        "          persist-credentials: false\n"
        "      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0\n",
        1,
    )
    workflow = workflow.replace(block, mutated, 1)

    errors = checker.check_native_workflow_boundaries(workflow)

    assert "windows-native checkout step must disable credential persistence" in errors


def test_native_workflow_rejects_clean_setting_outside_checkout_step() -> None:
    checker = _load_checker()
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    block = checker.workflow_job_block(workflow, "linux-native")
    assert block
    mutated = block.replace("          clean: true\n", "", 1).replace(
        "      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0\n",
        "      - name: Misleading clean setting\n"
        "        run: echo clean\n"
        "        env:\n"
        "          clean: true\n"
        "      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0\n",
        1,
    )
    workflow = workflow.replace(block, mutated, 1)

    errors = checker.check_native_workflow_boundaries(workflow)

    assert "linux-native checkout step must clean the workspace" in errors


def test_release_macos_x64_uses_current_intel_runner() -> None:
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")

    assert "runner: macos-15-intel" in workflow
    assert "runner: macos-13" not in workflow


def test_macos_pkg_install_path_is_not_relocatable() -> None:
    script = Path("scripts/make_macos_native.sh").read_text(encoding="utf-8")

    assert "pkgbuild --analyze" in script
    assert "BundleIsRelocatable false" in script
    assert "--component-plist" in script


def test_macos_dmg_creation_retries_resource_busy_failures() -> None:
    script = Path("scripts/make_macos_native.sh").read_text(encoding="utf-8")

    assert "create_macos_dmg()" in script
    assert 'hdiutil detach "/Volumes/$APP_NAME" -force' in script
    assert "for attempt in 1 2 3" in script
    assert '      return\n    else\n      status=$?\n    fi\n' in script
    assert '  return "$status"' in script
    assert '$(basename "${dmg%.dmg}").tmp.dmg' in script


def test_windows_wix_debug_sidecars_are_removed() -> None:
    script = Path("scripts/make_windows_native.ps1").read_text(encoding="utf-8")

    assert ".wixpdb" in script
    assert "Remove-Item -LiteralPath $WixPdb" in script


def test_windows_inno_setup_discovery_skips_unset_search_roots() -> None:
    script = Path("scripts/make_windows_native.ps1").read_text(encoding="utf-8")

    assert '[Environment]::GetEnvironmentVariable("LOCALAPPDATA")' in script
    assert '[Environment]::GetEnvironmentVariable("ProgramFiles(x86)")' in script
    assert '[Environment]::GetEnvironmentVariable("ProgramFiles")' in script
    assert "[string]::IsNullOrWhiteSpace($LocalAppData)" in script
    assert "[string]::IsNullOrWhiteSpace($ProgramFilesRoot)" in script
    assert "foreach ($Candidate in $Candidates)" in script


def test_windows_inno_setup_uses_literal_path_separators() -> None:
    script = Path("scripts/make_windows_native.ps1").read_text(encoding="utf-8")

    assert "OutputDir=$OutDir" in script
    assert "SetupIconFile=$IconPath" in script
    assert r'Source: "$Stage\*"' in script


def test_windows_native_package_builds_double_click_gui_launcher() -> None:
    script = Path("scripts/make_windows_native.ps1").read_text(encoding="utf-8")
    cli = Path("src/remote_ops_workspace/cli.py").read_text(encoding="utf-8")
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    smoke = Path("scripts/smoke_windows_native.ps1").read_text(encoding="utf-8")

    assert "row_gui_launcher.py" in script
    assert "from remote_ops_workspace.gui import main" in script
    assert "--name row-gui" in script
    assert "--windowed" in script
    assert "Copy-Item $RowGuiExe" in script
    assert "$PortableStage" in script
    assert "Remote Ops Workspace GUI.exe" in script
    assert "portable_entrypoints" in script
    assert '$PortableEntrypoints["desktop_gui"]' in script
    assert '$BuildGuiLauncher = $Arch -ne "x86"' in script
    assert "--exclude-module PyQt6" in script
    assert "--exclude-module remote_ops_workspace.gui" in script
    assert 'Path(sys.executable).with_name("row-gui.exe")' in cli
    assert 'getattr(sys, "frozen", False)' in cli
    assert '".[desktop,security,package,servers]"' in workflow
    assert "Test-RowGuiLauncher" in smoke
    assert "Test-PortableGuiLauncher" in smoke
    assert "Expand-Archive" in smoke
    assert "Remote Ops Workspace GUI.exe" in smoke
    assert "row-gui.exe" in smoke
    assert "timeout-minutes: 20" in workflow
    assert "Start-Process -FilePath $FilePath -ArgumentList $ArgumentList -NoNewWindow -Wait -PassThru" in smoke


@pytest.mark.parametrize("shell_name", ["powershell.exe", "pwsh.exe"])
def test_windows_portable_zip_is_readable_by_redistribution_scanner(tmp_path, shell_name) -> None:
    from scripts.collect_unsigned_runtime import DEFAULT_LIMITS, Observations, zip_members

    shell = shutil.which(shell_name) if os.name == "nt" else None
    if shell is None:
        pytest.skip(f"requires {shell_name} on Windows")
    stage = tmp_path / "portable stage"
    files = {"bin/row.exe": b"cli", "Remote Ops Workspace GUI.exe": b"gui", "docs/café.txt": b"notice"}
    for member, data in files.items():
        path = stage / member
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    output = tmp_path / "portable.zip"
    output.write_bytes(b"previous archive")

    builder = Path("scripts/make_windows_native.ps1").resolve()
    assert "Write-WindowsPortableZip -Source $PortableStage -Destination $NativeZip" in builder.read_text(
        encoding="utf-8"
    )
    probe = tmp_path / "write-portable.ps1"
    probe.write_text(
        '''
param($Builder, $Stage, $Output)
$ErrorActionPreference = "Stop"
$Ast = [System.Management.Automation.Language.Parser]::ParseFile($Builder, [ref]$null, [ref]$null)
$Function = $Ast.Find({
  param($Node)
  $Node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
  $Node.Name -eq "Write-WindowsPortableZip"
}, $true)
. ([scriptblock]::Create($Function.Extent.Text))
Write-WindowsPortableZip -Source $Stage -Destination $Output
''',
        encoding="ascii",
    )
    result = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(probe), str(builder), str(stage), str(output)],
        capture_output=True, text=True, check=False, timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert dict(zip_members(output.read_bytes(), Observations(DEFAULT_LIMITS))) == files
    assert not list(tmp_path.glob("portable.zip.*.tmp"))


@pytest.mark.parametrize("use_command_name", [False, True])
def test_windows_pyinstaller_uses_a_private_build_path_and_restores_it(tmp_path, use_command_name) -> None:
    if os.name != "nt":
        pytest.skip("requires Windows DLL search paths")
    shell = shutil.which("powershell") or shutil.which("pwsh")
    assert shell is not None
    python = Path(sys.executable)
    shutil.copyfile(python, tmp_path / python.name)
    probe = tmp_path / "probe.ps1"
    probe.write_text(
        '''
$ErrorActionPreference = "Stop"
$Builder = $env:ROW_BUILD_TEST_SCRIPT
$Ast = [System.Management.Automation.Language.Parser]::ParseFile($Builder, [ref]$null, [ref]$null)
$Function = $Ast.Find({
  param($Node)
  $Node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
  $Node.Name -eq "Invoke-WindowsPyInstaller"
}, $true)
. ([scriptblock]::Create($Function.Extent.Text))
$OriginalPath = $env:PATH
$Python = $env:ROW_BUILD_TEST_COMMAND
$ExpectedExecutable = $env:ROW_BUILD_TEST_PYTHON
$ExpectedPath = @(
  [Environment]::SystemDirectory
  $env:SystemRoot
  (Split-Path -Parent $ExpectedExecutable)
) -join [IO.Path]::PathSeparator

Invoke-WindowsPyInstaller -Python $Python -Build {
  param([string]$Executable)
  if ($Executable -ne $ExpectedExecutable -or $env:PATH -ne $ExpectedPath) {
    throw "PyInstaller received an unexpected executable or PATH"
  }
  & $Executable -c 'raise SystemExit(0)'
}
if ($env:PATH -ne $OriginalPath) { throw "PATH was changed after successful packaging" }

$Failed = $false
try {
  Invoke-WindowsPyInstaller -Python $Python -Build {
    param([string]$Executable)
    & $Executable -c 'raise SystemExit(17)'
  }
} catch {
  if ($_.Exception.Message -ne "PyInstaller failed with exit code 17") { throw }
  $Failed = $true
}
if (!$Failed -or $env:PATH -ne $OriginalPath) {
  throw "Packaging failure was not reported or PATH was not restored"
}
exit 0
''',
        encoding="ascii",
    )
    env = {
        **os.environ,
        "PATH": os.pathsep.join((str(python.parent), str(tmp_path), os.environ["PATH"])),
        "ROW_BUILD_TEST_COMMAND": python.stem if use_command_name else str(python),
        "ROW_BUILD_TEST_PYTHON": str(python),
        "ROW_BUILD_TEST_SCRIPT": str(Path("scripts/make_windows_native.ps1").resolve()),
    }
    result = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(probe)],
        env=env, capture_output=True, text=True, check=False, timeout=20,
    )
    assert result.returncode == 0, result.stderr


def test_windows_native_package_embeds_product_icon_everywhere() -> None:
    checker = _load_checker()
    script = Path("scripts/make_windows_native.ps1").read_text(encoding="utf-8")
    gui = Path("src/remote_ops_workspace/gui.py").read_text(encoding="utf-8")

    assert checker.check_windows_application_icon() == []
    assert "--icon $IconIco" in script
    assert "SetupIconFile=$IconPath" in script
    assert 'RemoteOpsWorkspaceIcon' in script
    assert "app.setWindowIcon(icon)" in gui
    assert "SetCurrentProcessExplicitAppUserModelID" in gui


def test_windows_native_gui_embeds_per_monitor_v2_manifest() -> None:
    checker = _load_checker()
    script = Path("scripts/make_windows_native.ps1").read_text(encoding="utf-8")
    manifest = Path(
        "src/remote_ops_workspace/assets/remote_ops_workspace_gui.manifest"
    ).read_text(encoding="utf-8")

    assert checker.check_windows_gui_dpi_manifest() == []
    assert "--manifest $GuiManifest" in script
    assert "PerMonitorV2, PerMonitor" in manifest
    assert "true/pm" in manifest
    assert 'requestedExecutionLevel level="asInvoker" uiAccess="false"' in manifest


def _load_checker():
    path = Path("scripts/check_native_release_hardening.py")
    spec = importlib.util.spec_from_file_location("check_native_release_hardening_script", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module
