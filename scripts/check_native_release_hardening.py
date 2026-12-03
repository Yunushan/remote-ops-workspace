from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

NATIVE_SCRIPTS = {
    "windows": ROOT / "scripts" / "make_windows_native.ps1",
    "macos": ROOT / "scripts" / "make_macos_native.sh",
    "linux": ROOT / "scripts" / "make_linux_native.sh",
}

CHECKSUM_PATTERNS = {
    "windows": "remote-ops-workspace-v$Version-windows-$Arch-native-SHA256SUMS.txt",
    "macos": "remote-ops-workspace-v{version}-macos-{arch}-native-SHA256SUMS.txt",
    "linux": "remote-ops-workspace-v{version}-linux-{appimage_arch}-native-SHA256SUMS.txt",
}

WORKFLOW_NATIVE_JOBS = ("windows-native", "macos-native", "linux-native")
SIGNING_READINESS_OUTPUTS = {
    "windows_release_signing_ready": "steps.signing-readiness.outputs.windows_ready",
    "macos_release_signing_ready": "steps.signing-readiness.outputs.macos_ready",
    "signed_native_publish_ready": "steps.signing-readiness.outputs.signed_native_ready",
    "candidate_build_ready": "steps.signing-readiness.outputs.candidate_build_ready",
}


def main() -> int:
    errors: list[str] = []
    errors.extend(check_line_endings())
    errors.extend(check_native_checksum_sidecars())
    errors.extend(check_native_manifest_integrity())
    errors.extend(check_pyinstaller_launchers())
    errors.extend(check_windows_gui_launcher())
    errors.extend(check_windows_application_icon())
    errors.extend(check_windows_gui_dpi_manifest())
    errors.extend(check_windows_wix_debug_sidecars())
    errors.extend(check_macos_dmg_creation_retry())
    errors.extend(check_linux_appimagetool_download())
    errors.extend(check_native_workflow_boundaries())
    errors.extend(check_macos_signing_wrapper())
    if errors:
        for error in errors:
            print(f"native release hardening: {error}", file=sys.stderr)
        return 1
    print("native release hardening passed")
    return 0


def check_line_endings() -> list[str]:
    errors: list[str] = []
    gitattributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    if "*.sh text eol=lf" not in gitattributes:
        errors.append(".gitattributes must force LF line endings for shell scripts")
    for path in sorted((ROOT / "scripts").glob("*.sh")) + sorted((ROOT / "installers").glob("*.sh")):
        if b"\r\n" in path.read_bytes():
            errors.append(f"{display(path)} must use LF line endings for POSIX shell compatibility")
    return errors


def check_native_checksum_sidecars() -> list[str]:
    errors: list[str] = []
    for platform, path in NATIVE_SCRIPTS.items():
        text = path.read_text(encoding="utf-8")
        if "SHA256SUMS.txt" not in text:
            errors.append(f"{display(path)} must write a native SHA256SUMS sidecar")
        if CHECKSUM_PATTERNS[platform] not in text:
            errors.append(f"{display(path)} missing expected checksum filename pattern")
        if "Get-FileHash -Algorithm SHA256" not in text and "sha256_file(path)" not in text:
            errors.append(f"{display(path)} must hash native artifacts with SHA-256")
    return errors


def check_native_manifest_integrity() -> list[str]:
    errors: list[str] = []
    for path in NATIVE_SCRIPTS.values():
        text = path.read_text(encoding="utf-8")
        if "size_bytes" not in text:
            errors.append(f"{display(path)} native manifest must include size_bytes")
        if "sha256" not in text.lower():
            errors.append(f"{display(path)} native manifest must include sha256")
        if "GITHUB_REF_NAME" not in text:
            errors.append(f"{display(path)} must reject tag/version mismatches")
    linux = NATIVE_SCRIPTS["linux"].read_text(encoding="utf-8")
    if "RELEASE_TAG" not in linux or "GITHUB_REF_TYPE" not in linux or "EXPECTED_TAG" not in linux:
        errors.append(
            "scripts/make_linux_native.sh must bind manual evidence builds with RELEASE_TAG "
            "while keeping tag-ref version mismatch checks"
        )
    return errors


def check_pyinstaller_launchers() -> list[str]:
    errors: list[str] = []
    cli_launcher_requirements = {
        "linux": ("row_launcher.py", "from remote_ops_workspace.cli import main", "raise SystemExit(main())"),
        "windows": ("row_launcher.py", "from remote_ops_workspace.cli import main", "raise SystemExit(main())"),
    }
    for platform, requirements in cli_launcher_requirements.items():
        path = NATIVE_SCRIPTS[platform]
        text = path.read_text(encoding="utf-8")
        for requirement in requirements:
            if requirement not in text:
                errors.append(f"{display(path)} must build PyInstaller from a package-aware CLI launcher")
        if "src/remote_ops_workspace/__main__.py" in text or "src\\remote_ops_workspace\\__main__.py" in text:
            errors.append(f"{display(path)} must not pass package __main__.py directly to PyInstaller")

    for platform, path in NATIVE_SCRIPTS.items():
        text = path.read_text(encoding="utf-8")
        required_count = 2 if platform == "windows" else 1
        if text.count("--collect-data remote_ops_workspace") < required_count:
            errors.append(
                f"{display(path)} must collect packaged runtime configuration and assets "
                "for every PyInstaller executable"
            )
        config_source = "$Root\\configs;remote_ops_workspace/configs" if platform == "windows" else "$ROOT/configs:remote_ops_workspace/configs"
        web_source = "$Root\\apps\\web;remote_ops_workspace/web" if platform == "windows" else "$ROOT/apps/web:remote_ops_workspace/web"
        for source, label in (
            (config_source, "runtime configuration"),
            (web_source, "Web/PWA assets"),
        ):
            if text.count(source) < required_count:
                errors.append(
                    f"{display(path)} must bundle {label} for every PyInstaller executable"
                )

    macos = NATIVE_SCRIPTS["macos"].read_text(encoding="utf-8")
    if (
        "remote_ops_workspace_gui_launcher.py" not in macos
        or "sys.argv[1:]" not in macos
        or 'main(arguments or ["gui"])' not in macos
    ):
        errors.append("scripts/make_macos_native.sh must build PyInstaller from the GUI launcher")
    if "BundleIsRelocatable false" not in macos:
        errors.append("scripts/make_macos_native.sh must make the app bundle non-relocatable in PKG builds")
    return errors


def check_windows_wix_debug_sidecars() -> list[str]:
    text = NATIVE_SCRIPTS["windows"].read_text(encoding="utf-8")
    errors: list[str] = []
    if ".wixpdb" not in text or "Remove-Item -LiteralPath $WixPdb" not in text:
        errors.append("scripts/make_windows_native.ps1 must remove WiX .wixpdb sidecars from release output")
    return errors


def check_windows_gui_launcher() -> list[str]:
    script = NATIVE_SCRIPTS["windows"].read_text(encoding="utf-8")
    cli = (ROOT / "src" / "remote_ops_workspace" / "cli.py").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    windows_job = workflow_job_block(workflow, "windows-native")
    smoke = (ROOT / "scripts" / "smoke_windows_native.ps1").read_text(encoding="utf-8")
    smoke_contract = (ROOT / "configs" / "native_installer_smoke.json").read_text(encoding="utf-8")
    errors: list[str] = []
    required_script_snippets = {
        "row_gui_launcher.py": "GUI PyInstaller launcher source",
        "from remote_ops_workspace.gui import main": "GUI launcher entry point",
        "--name row-gui": "row-gui executable name",
        "--windowed": "no-console GUI executable mode",
        "Copy-Item $RowGuiExe": "row-gui.exe copied into the native package stage",
        "$PortableStage": "separate portable zip staging directory",
        "Remote Ops Workspace GUI.exe": "top-level portable GUI launcher alias",
        "portable_entrypoints": "native manifest portable entrypoint map",
        "$PortableEntrypoints[\"desktop_gui\"]": "manifest desktop GUI entrypoint",
        "$BuildGuiLauncher = $Arch -ne \"x86\"": "x86 PyQt6 wheel guard",
        "--exclude-module PyQt6": "PyQt6 exclusion from the CLI row.exe launcher",
        "--exclude-module remote_ops_workspace.gui": "GUI module exclusion from the CLI row.exe launcher",
    }
    for snippet, label in required_script_snippets.items():
        if snippet not in script:
            errors.append(f"scripts/make_windows_native.ps1 missing {label}: {snippet}")
    required_cli_snippets = {
        "getattr(sys, \"frozen\", False)": "frozen executable detection",
        "Path(sys.executable).with_name(\"row-gui.exe\")": "sibling GUI launcher delegation",
        "command = [str(gui_launcher)]": "row-gui.exe subprocess argument preparation",
        "subprocess.run(command, check=False)": "row-gui.exe subprocess launch",
    }
    for snippet, label in required_cli_snippets.items():
        if snippet not in cli:
            errors.append(f"src/remote_ops_workspace/cli.py missing Windows GUI delegation {label}: {snippet}")
    if '".[desktop,security,package,servers]"' not in workflow or "matrix.arch" not in workflow:
        errors.append("release workflow must install the desktop extra for Windows GUI-capable native builds")
    if "Test-RowGuiLauncher" not in smoke or "row-gui.exe" not in smoke:
        errors.append("scripts/smoke_windows_native.ps1 must verify the installed Windows GUI launcher")
    if "Expand-Archive" not in smoke or "Test-PortableGuiLauncher" not in smoke:
        errors.append("scripts/smoke_windows_native.ps1 must verify the Windows native portable zip")
    if "Remote Ops Workspace GUI.exe" not in smoke:
        errors.append("scripts/smoke_windows_native.ps1 must verify the top-level portable GUI alias")
    signed_reference_check = (
        '    if ($RequireReleaseSigning) {\n'
        '      Assert-TimestampedAuthenticode $ExpectedPath\n'
        '    }\n'
        '    $ExpectedHash = (Get-FileHash -LiteralPath $ExpectedPath -Algorithm SHA256)'
    )
    if signed_reference_check not in smoke:
        errors.append("Windows native smoke must verify launcher signatures before binding reference hashes")
    if "Run Windows native installer smoke tests" not in windows_job or "timeout-minutes: 20" not in windows_job:
        errors.append("release workflow must bound Windows native installer smoke with timeout-minutes")
    if "row-gui.exe proves bounded frozen Windows GUI startup" not in smoke_contract:
        errors.append("configs/native_installer_smoke.json must document Windows GUI launcher verification")
    return errors


def check_windows_application_icon() -> list[str]:
    errors: list[str] = []
    icon_svg = ROOT / "src" / "remote_ops_workspace" / "assets" / "remote_ops_workspace.svg"
    icon_ico = ROOT / "src" / "remote_ops_workspace" / "assets" / "remote_ops_workspace.ico"
    for icon in (icon_svg, icon_ico):
        if not icon.is_file() or icon.is_symlink():
            errors.append(f"Windows application icon must be a plain file: {display(icon)}")
    if icon_ico.is_file() and icon_ico.read_bytes()[:4] != b"\x00\x00\x01\x00":
        errors.append("Windows application icon must be a valid ICO file")
    gui = (ROOT / "src" / "remote_ops_workspace" / "gui.py").read_text(encoding="utf-8")
    for snippet, label in {
        "def application_icon_path()": "packaged icon path helper",
        "def set_windows_taskbar_app_id()": "Windows taskbar identity helper",
        "SetCurrentProcessExplicitAppUserModelID": "Windows taskbar identity call",
        "app.setWindowIcon(icon)": "application icon assignment",
        "self.setWindowIcon(_application_instance().windowIcon())": (
            "guarded main-window icon assignment"
        ),
    }.items():
        if snippet not in gui:
            errors.append(f"src/remote_ops_workspace/gui.py missing {label}: {snippet}")
    script = NATIVE_SCRIPTS["windows"].read_text(encoding="utf-8")
    for snippet, label in {
        "$IconSvg": "vector icon asset",
        "$IconIco": "Windows ICO asset",
        "--icon $IconIco": "PyInstaller executable icon",
        '--add-data "$IconSvg;remote_ops_workspace/assets"': "frozen GUI icon data",
        "SetupIconFile=$IconPath": "Inno Setup icon",
        '<Icon Id="RemoteOpsWorkspaceIcon" SourceFile="$IconSource" />': "WiX product icon",
    }.items():
        if snippet not in script:
            errors.append(f"scripts/make_windows_native.ps1 missing {label}: {snippet}")
    return errors


def check_windows_gui_dpi_manifest() -> list[str]:
    errors: list[str] = []
    manifest = (
        ROOT
        / "src"
        / "remote_ops_workspace"
        / "assets"
        / "remote_ops_workspace_gui.manifest"
    )
    if not manifest.is_file() or manifest.is_symlink():
        return [
            "Windows GUI DPI manifest must be a tracked plain file: "
            f"{display(manifest)}"
        ]
    text = manifest.read_text(encoding="utf-8")
    for snippet, label in {
        '<requestedExecutionLevel level="asInvoker" uiAccess="false"': (
            "non-elevated execution policy"
        ),
        '<dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">': (
            "legacy per-monitor DPI declaration"
        ),
        "true/pm": "legacy per-monitor DPI value",
        '<dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">': (
            "modern DPI declaration"
        ),
        "PerMonitorV2, PerMonitor": "modern Per-Monitor-V2 DPI value",
        '<longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">': (
            "long-path declaration"
        ),
    }.items():
        if snippet not in text:
            errors.append(f"{display(manifest)} missing {label}: {snippet}")
    script = NATIVE_SCRIPTS["windows"].read_text(encoding="utf-8")
    if "$GuiManifest" not in script or "--manifest $GuiManifest" not in script:
        errors.append(
            "scripts/make_windows_native.ps1 must embed the explicit DPI manifest "
            "into row-gui.exe"
        )
    package_config = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    if '"assets/*.manifest"' not in package_config:
        errors.append("pyproject.toml must include the Windows GUI manifest as package data")
    return errors


def check_macos_dmg_creation_retry() -> list[str]:
    text = NATIVE_SCRIPTS["macos"].read_text(encoding="utf-8")
    errors: list[str] = []
    required = {
        "create_macos_dmg()": "retryable DMG creation helper",
        "hdiutil detach \"/Volumes/$APP_NAME\" -force": "stale volume detach before retry",
        "for attempt in 1 2 3": "bounded hdiutil retry loop",
        "$(basename \"${dmg%.dmg}\").tmp.dmg": "temporary DMG output path",
    }
    for snippet, label in required.items():
        if snippet not in text:
            errors.append(f"scripts/make_macos_native.sh missing {label}: {snippet}")
    return errors


def check_linux_appimagetool_download(script_text: str | None = None) -> list[str]:
    text = script_text if script_text is not None else NATIVE_SCRIPTS["linux"].read_text(encoding="utf-8")
    errors: list[str] = []
    if "APPIMAGETOOL_VERSION" not in text or '!= "1.9.1"' not in text:
        errors.append("make_linux_native.sh must enforce reviewed appimagetool release 1.9.1")
    if "releases/download/${APPIMAGETOOL_VERSION}/" not in text or "/continuous/" in text:
        errors.append("make_linux_native.sh must download appimagetool from an immutable versioned URL")
    if (
        'if [[ "$APPIMAGETOOL_SHA256" != "$EXPECTED_APPIMAGETOOL_SHA256" ]]' not in text
        or 'echo "${EXPECTED_APPIMAGETOOL_SHA256}  ${APPIMAGETOOL}" | sha256sum -c -' not in text
    ):
        errors.append("make_linux_native.sh must require reviewed checksum verification before execution")
    if "command -v appimagetool" in text:
        errors.append("make_linux_native.sh must not execute an unverified PATH appimagetool")
    if "AppImageKit/releases/download/continuous" in text:
        errors.append("make_linux_native.sh must not use the obsolete AppImageKit appimagetool URL")
    return errors


def check_native_workflow_boundaries(workflow: str | None = None) -> list[str]:
    workflow_text = workflow if workflow is not None else (ROOT / ".github" / "workflows" / "release.yml").read_text(
        encoding="utf-8"
    )
    errors: list[str] = []
    for job in WORKFLOW_NATIVE_JOBS:
        block = workflow_job_block(workflow_text, job)
        if not block:
            errors.append(f"release workflow missing native job: {job}")
            continue
        errors.extend(check_checkout_step(block, job=job))
        if "if-no-files-found: error" not in block:
            errors.append(f"{job} artifact upload must fail when native assets are missing")
    if "permissions:\n  contents: read" not in workflow_text:
        errors.append("release workflow native jobs must inherit read-only contents permission")
    if "runner: macos-13" in workflow_text:
        errors.append("macOS x64 release builds must not use the deprecated macos-13 runner label")
    if "runner: macos-15-intel" not in workflow_text:
        errors.append("macOS x64 release builds must use the Intel macos-15-intel runner")
    errors.extend(check_signing_readiness_gate(workflow_text))
    errors.extend(check_release_gui_archive_steps(workflow_text))
    return errors


def check_release_gui_archive_steps(workflow: str) -> list[str]:
    errors = []
    for platform, label in (("windows", "Windows"), ("macos", "macOS")):
        job = workflow_job_block(workflow, f"{platform}-native")
        verify = workflow_step_block(job, f"name: Verify {label} frozen GUI module inventory")
        smoke = workflow_step_block(job, f"name: Run {label} native installer smoke tests")
        upload = workflow_step_block(job, f"name: Retain installed {label} GUI workflow evidence")
        condition = ["        if: ${{ matrix.arch != 'x86' }}"] if platform == "windows" else []
        command = (
            "        run: python scripts/candidate_native_proof.py verify-gui "
            f'--target "{platform}-${{{{ matrix.arch }}}}" --asset-dir native-dist/{platform}'
        )
        if (
            not all((smoke, verify, upload))
            or not job.index(smoke) < job.index(verify) < job.index(upload)
            or verify.splitlines()[1:] != [*condition, command]
        ):
            errors.append(f"{platform}-native must require the frozen GUI archive check after installer smoke")
        path = f"build/native-smoke/{platform}-${{{{ matrix.arch }}}}/"
        for member in ("gui-*", "candidate-runtime-byte-binding.json"):
            if f"            {path}{member}" not in upload.splitlines():
                errors.append(f"{platform}-native must retain {member} with the GUI evidence")
    return errors


def check_signing_readiness_gate(workflow: str) -> list[str]:
    preflight = workflow_job_block(workflow, "release-preflight")
    errors: list[str] = []
    if "environment: release" not in preflight:
        errors.append("release-preflight must read protected signing material from the release environment")
    for output, step_output in SIGNING_READINESS_OUTPUTS.items():
        if f"{output}: ${{{{ {step_output} }}}}" not in preflight:
            errors.append(f"release-preflight missing signing-readiness output: {output}")
    for snippet, label in {
        "- name: Detect release signing readiness": "signing readiness detection step",
        "id: signing-readiness": "signing readiness step identifier",
        "ROW_WINDOWS_CERTIFICATE_BASE64: ${{ secrets.ROW_WINDOWS_CERTIFICATE_BASE64 }}": (
            "Windows signing certificate readiness input"
        ),
        "ROW_MACOS_CERTIFICATE_BASE64: ${{ secrets.ROW_MACOS_CERTIFICATE_BASE64 }}": (
            "macOS signing certificate readiness input"
        ),
        'echo "windows_ready=$windows_ready"': "Windows signing readiness output",
        'echo "macos_ready=$macos_ready"': "macOS signing readiness output",
        'echo "signed_native_ready=$signed_native_ready"': "combined signing readiness output",
        'echo "candidate_build_ready=$candidate_build_ready"': "candidate readiness output",
        "versioned-unsigned-release.yml": "separate unsigned-preview guidance",
    }.items():
        if snippet not in preflight:
            errors.append(f"release-preflight missing {label}: {snippet}")
    signing = workflow_step_block(preflight, "name: Detect release signing readiness")
    for target in ("windows", "macos"):
        expected = (
            f"          {target}_ready=false\n"
            f"          if python -I scripts/check_release_signing_inputs.py {target}; then\n"
            f"            {target}_ready=true\n"
            "          fi"
        )
        if expected not in signing:
            errors.append(f"release-preflight must validate {target} signing inputs before marking them ready")
    refusal = (
        '          if [[ "$signed_native_ready" != true ]]; then\n'
        '            echo "::error::Signed candidates require valid Windows signing and macOS signing and notarization credentials."\n'
        '            echo "::notice::For an unsigned versioned preview, dispatch versioned-unsigned-release.yml from the exact tag."\n'
        "            exit 1\n"
        "          fi"
    )
    if refusal not in signing:
        errors.append("release-preflight must fail a signed candidate dispatch when signing is unavailable")
    if "allow_unsigned_preview:" in workflow:
        errors.append("production candidate workflow must not expose an unsigned-preview input")
    if "softprops/action-gh-release" in workflow or "UNSIGNED PREVIEW" in workflow:
        errors.append("production candidate workflow must not own preview publication")
    for job in ("windows-native", "macos-native", "linux-native"):
        block = workflow_job_block(workflow, job)
        if "needs.release-preflight.outputs.candidate_build_ready == 'true'" not in block:
            errors.append(f"{job} must require signed production candidate readiness")
    windows = workflow_job_block(workflow, "windows-native")
    windows_rehearsal = workflow_step_block(windows, "name: Rehearse Windows signing on the release runner")
    windows_build = workflow_step_block(windows, "name: Build Windows EXE and MSI installers")
    if not native_rehearsal_required(
        windows, windows_rehearsal, shell="pwsh", command=r".\scripts\sign_windows_artifact.ps1 -Rehearse",
        secrets=("ROW_WINDOWS_CERTIFICATE_BASE64", "ROW_WINDOWS_CERTIFICATE_PASSWORD", "ROW_WINDOWS_TIMESTAMP_URL"),
    ):
        errors.append("windows-native must require the native signing rehearsal before build setup")
    if 'throw "Production candidate Windows builds require protected release signing"' not in windows:
        errors.append("windows-native must fail closed when release signing is unavailable")
    windows_smoke = workflow_step_block(windows, "name: Run Windows native installer smoke tests")
    if not re.search(r"(?m)^\s+run: .*smoke_windows_native\.ps1 .* -RequireReleaseSigning\s*$", windows_smoke):
        errors.append("windows-native must reverify the signed installers before running smoke tests")
    macos = workflow_job_block(workflow, "macos-native")
    macos_rehearsal = workflow_step_block(macos, "name: Rehearse macOS signing on the release runner")
    if not native_rehearsal_required(
        macos, macos_rehearsal, shell="bash", command="bash scripts/with_macos_release_signing.sh --rehearse",
        secrets=(
            "ROW_MACOS_CERTIFICATE_BASE64", "ROW_MACOS_CERTIFICATE_PASSWORD", "ROW_MACOS_SIGN_IDENTITY",
            "ROW_MACOS_INSTALLER_SIGN_IDENTITY", "ROW_MACOS_NOTARY_KEY_BASE64", "ROW_MACOS_NOTARY_KEY_ID",
            "ROW_MACOS_NOTARY_ISSUER",
        ),
    ):
        errors.append("macos-native must require the native signing rehearsal before build setup")
    if "Production candidate macOS builds require protected release signing" not in macos:
        errors.append("macos-native must fail closed when release signing is unavailable")
    macos_smoke = workflow_step_block(macos, "name: Run macOS native installer smoke tests")
    if not re.search(r"(?m)^\s+run: bash scripts/smoke_macos_native\.sh .* --require-release-signing\s*$", macos_smoke):
        errors.append("macos-native must reverify final signatures and stapled tickets before smoke tests")
    windows_other_steps = windows.replace(windows_rehearsal, "", 1).replace(windows_build, "", 1)
    if "GITHUB_ENV" in windows_rehearsal + windows_build or "secrets.ROW_" in windows_other_steps:
        errors.append("windows-native signing credentials must be scoped to its rehearsal and build steps")
    if "} finally {" not in windows_build or "Remove-Item -LiteralPath $CertificatePath" not in windows_build:
        errors.append("windows-native must remove its signing certificate when the build exits")
    macos_build = workflow_step_block(macos, "name: Build macOS DMG and PKG installers")
    macos_other_steps = macos.replace(macos_rehearsal, "", 1).replace(macos_build, "", 1)
    if "GITHUB_ENV" in macos_rehearsal + macos_build or "secrets.ROW_" in macos_other_steps:
        errors.append("macos-native signing credentials must be scoped to its rehearsal and build steps")
    expected_build = (
        '          EXPECTED_ARTIFACT_ARCH="${{ matrix.arch }}" PYTHON_BIN=python '
        'bash scripts/with_macos_release_signing.sh --build'
    )
    if expected_build not in macos_build.splitlines():
        errors.append("macos-native must build signed installers through the temporary keychain wrapper")
    preview = (ROOT / ".github" / "workflows" / "unsigned-preview.yml").read_text(
        encoding="utf-8"
    )
    for snippet, label in {
        "workflow_dispatch:": "manual preview trigger",
        "UNSIGNED PREVIEW": "explicit preview label",
        "prerelease: true": "mandatory preview prerelease marker",
    }.items():
        if snippet not in preview:
            errors.append(f"unsigned-preview.yml missing {label}: {snippet}")
    return errors


def native_rehearsal_required(block: str, step: str, *, shell: str, command: str, secrets: tuple[str, ...]) -> bool:
    start = block.find(step) if step else -1
    lines = step.splitlines()
    return (
        0 <= block.find("      - name: Verify frozen release source commit\n") < start
        < block.find("      - uses: actions/setup-python@")
        and f"        run: {command}" in lines
        and f"        shell: {shell}" in lines
        and not re.search(r"(?m)^        (?:if|continue-on-error):", step)
        and all(f"          {name}: ${{{{ secrets.{name} }}}}" in lines for name in secrets)
    )


def check_macos_signing_wrapper(script_text: str | None = None) -> list[str]:
    path = ROOT / "scripts" / "with_macos_release_signing.sh"
    text = script_text if script_text is not None else (path.read_text(encoding="utf-8") if path.is_file() else "")
    required = (
        "trap cleanup_signing_material EXIT",
        'security delete-keychain "$keychain"',
        'store-credentials "$profile" --keychain "$keychain"',
        'history --keychain "$keychain" --keychain-profile "$profile"',
        'ROW_REQUIRE_RELEASE_SIGNING=1 ROW_MACOS_SIGNING_KEYCHAIN="$keychain" ROW_MACOS_NOTARY_PROFILE="$profile"',
    )
    return [
        f"macOS signing wrapper missing temporary keychain boundary: {snippet}"
        for snippet in required if snippet not in text
    ]


def check_checkout_step(job_block: str, *, job: str) -> list[str]:
    if not re.search(r"(?m)^      - uses: actions/checkout@[0-9a-f]{40}(?:\s+#.*)?$", job_block):
        return [f"{job} missing repository checkout pinned to a 40-character commit SHA"]
    checkout = workflow_step_block(job_block, "uses: actions/checkout@")
    if not checkout:
        return [f"{job} missing repository checkout: uses: actions/checkout@<pinned-sha>"]
    errors: list[str] = []
    if "persist-credentials: false" not in checkout:
        errors.append(f"{job} checkout step must disable credential persistence")
    if "clean: true" not in checkout:
        errors.append(f"{job} checkout step must clean the workspace")
    return errors


def workflow_job_block(workflow: str, job: str) -> str:
    match = re.search(rf"(?ms)^  {re.escape(job)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)", workflow)
    return match.group(1) if match else ""


def workflow_step_block(job_block: str, marker: str) -> str:
    pattern = rf"(?ms)^      - {re.escape(marker)}[^\n]*\n(.*?)(?=^      - |\Z)"
    match = re.search(pattern, job_block)
    return match.group(0) if match else ""


def display(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


if __name__ == "__main__":
    raise SystemExit(main())
