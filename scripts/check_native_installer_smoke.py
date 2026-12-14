from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "configs" / "native_installer_smoke.json"
MATRIX_PATH = ROOT / "configs" / "release_matrix.json"
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "release.yml"
REQUIRED_LIFECYCLE_STEPS = ("install", "verify", "upgrade", "uninstall")
RUNTIME_RESOURCE_COMMAND = "platforms --json"
RUNTIME_RESOURCE_ARRAYS = ("release_architectures", "windows_legacy_targets")
RUNTIME_RESOURCE_LIFECYCLE_STEPS = ("verify", "upgrade")
REQUIRED_FORMATS = {"exe", "msi", "dmg", "pkg", "deb", "rpm", "AppImage"}
FORMAT_SUFFIXES = {
    "exe": "-setup.exe",
    "msi": ".msi",
    "dmg": ".dmg",
    "pkg": ".pkg",
    "deb": ".deb",
    "rpm": ".rpm",
    "AppImage": ".AppImage",
}


def main() -> int:
    errors: list[str] = []
    config = load_json(CONFIG_PATH, errors)
    matrix = load_json(MATRIX_PATH, errors)
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8") if WORKFLOW_PATH.exists() else ""
    if not workflow:
        errors.append("missing .github/workflows/release.yml")

    if config:
        errors.extend(check_config_schema(config))
        errors.extend(check_scripts_exist(config))
        if workflow:
            errors.extend(check_workflow_wiring(config, workflow))
        errors.extend(check_docs(config))
    if config and matrix:
        errors.extend(check_release_matrix_formats(config, matrix))

    if errors:
        for error in errors:
            print(f"native installer smoke: {error}", file=sys.stderr)
        return 1
    print("native installer smoke contract passed")
    return 0


def check_config_schema(config: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if config.get("schema_version") != 2:
        errors.append("configs/native_installer_smoke.json schema_version must be 2")
    resource_probe = require_mapping(config, "runtime_resource_probe", errors)
    if resource_probe.get("command") != RUNTIME_RESOURCE_COMMAND:
        errors.append(
            "runtime_resource_probe command must be "
            f"{RUNTIME_RESOURCE_COMMAND!r}"
        )
    resource_arrays = tuple(resource_probe.get("required_json_arrays", []))
    if resource_arrays != RUNTIME_RESOURCE_ARRAYS:
        errors.append(
            "runtime_resource_probe required_json_arrays must be "
            f"{list(RUNTIME_RESOURCE_ARRAYS)!r}"
        )
    resource_steps = tuple(resource_probe.get("lifecycle_steps", []))
    if resource_steps != RUNTIME_RESOURCE_LIFECYCLE_STEPS:
        errors.append(
            "runtime_resource_probe lifecycle_steps must be "
            f"{list(RUNTIME_RESOURCE_LIFECYCLE_STEPS)!r}"
        )
    required = {str(item) for item in config.get("required_formats", [])}
    if required != REQUIRED_FORMATS:
        errors.append(
            "required_formats must cover native installer formats "
            f"(expected {sorted(REQUIRED_FORMATS)}, got {sorted(required)})"
        )
    platforms = require_mapping(config, "platforms", errors)
    seen_formats: set[str] = set()
    for platform, raw_platform in platforms.items():
        if not isinstance(raw_platform, dict):
            errors.append(f"platform {platform} smoke config must be an object")
            continue
        for key in ("workflow_job", "script", "dist"):
            if not str(raw_platform.get(key, "")).strip():
                errors.append(f"platform {platform} smoke config missing {key}")
        formats = raw_platform.get("formats")
        if not isinstance(formats, list) or not formats:
            errors.append(f"platform {platform} must define non-empty formats")
            continue
        for raw_format in formats:
            if not isinstance(raw_format, dict):
                errors.append(f"platform {platform} format entries must be objects")
                continue
            format_name = str(raw_format.get("format", ""))
            seen_formats.add(format_name)
            if format_name not in REQUIRED_FORMATS:
                errors.append(f"unknown native installer smoke format: {format_name}")
            artifact_glob = str(raw_format.get("artifact_glob", ""))
            expected_suffix = FORMAT_SUFFIXES.get(format_name)
            if expected_suffix and expected_suffix not in artifact_glob:
                errors.append(f"{platform} {format_name} artifact_glob must include {expected_suffix}")
            lifecycle = raw_format.get("lifecycle")
            if not isinstance(lifecycle, dict):
                errors.append(f"{platform} {format_name} must define lifecycle commands")
                continue
            for step in REQUIRED_LIFECYCLE_STEPS:
                if not str(lifecycle.get(step, "")).strip():
                    errors.append(f"{platform} {format_name} lifecycle missing {step}")
            for step in RUNTIME_RESOURCE_LIFECYCLE_STEPS:
                if RUNTIME_RESOURCE_COMMAND not in str(lifecycle.get(step, "")):
                    errors.append(
                        f"{platform} {format_name} lifecycle {step} must execute "
                        f"{RUNTIME_RESOURCE_COMMAND} from the installed artifact"
                    )
    if seen_formats != REQUIRED_FORMATS:
        errors.append(
            "native installer smoke formats must match required formats "
            f"(expected {sorted(REQUIRED_FORMATS)}, got {sorted(seen_formats)})"
        )
    return errors


def check_scripts_exist(config: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for platform, raw_platform in config.get("platforms", {}).items():
        if not isinstance(raw_platform, dict):
            continue
        script = ROOT / str(raw_platform.get("script", ""))
        if not script.exists():
            errors.append(f"{platform} smoke script missing: {repo_path(script)}")
            continue
        text = script.read_text(encoding="utf-8")
        for raw_format in raw_platform.get("formats", []):
            if not isinstance(raw_format, dict):
                continue
            format_name = str(raw_format.get("format", ""))
            suffix = FORMAT_SUFFIXES.get(format_name, format_name)
            if suffix not in text and format_name.lower() not in text.lower():
                errors.append(f"{repo_path(script)} must mention smoke format {format_name}")
        for step in REQUIRED_LIFECYCLE_STEPS:
            if step not in text.lower():
                errors.append(f"{repo_path(script)} must mention {step} smoke lifecycle")
        errors.extend(check_runtime_resource_script(str(platform), script, text))
        if str(platform) in {"windows", "macos"}:
            errors.extend(check_gui_runtime_script(str(platform), text))
        if str(platform) == "linux":
            errors.extend(check_linux_smoke_source_binding(script, text))
    return errors


def check_gui_runtime_script(platform: str, text: str) -> list[str]:
    shared = {"--smoke-json": "packaged GUI invocation", "screenshot_sha256": "paint digest verification"}
    if platform == "windows":
        required = {
            **shared, "Test-PackagedGui $GuiPath": "installed GUI execution",
            "Test-PackagedGui $RootGuiPath": "portable GUI execution",
            "-WindowStyle Normal": "normal GUI launch", "WaitForExit(25000)": "bounded GUI execution",
            '$Result.frozen -ne $true': "frozen runtime proof",
            '$Result.qt_platform -ne "windows"': "native Qt platform proof",
            "Get-FileHash -LiteralPath $Image": "paint byte verification",
            '$Result.profile_selected -ne $true': "real profile selection proof",
        }
    else:
        required = {
            **shared, 'verify_app_gui "$DMG_APP"': "installed DMG GUI execution",
            'verify_app_gui "$PKG_APP"': "installed PKG GUI execution",
            "timeout=25": "bounded GUI execution", 'payload.get("frozen") is not True': "frozen runtime proof",
            'payload.get("qt_platform") != "cocoa"': "native Qt platform proof",
            "hashlib.sha256(image.read_bytes())": "paint byte verification",
            '"profile_selected"': "real profile selection proof",
        }
    return [f"{platform} native GUI smoke missing {label}" for snippet, label in required.items() if snippet not in text]


def check_runtime_resource_script(platform: str, script: Path, text: str) -> list[str]:
    errors: list[str] = []
    required_snippets = {
        "windows": {
            "Test-RowRuntimeResources": "installed CLI resource-probe helper",
            "platforms --json": "installed CLI platform catalog invocation",
            "ConvertFrom-Json": "platform catalog JSON parsing",
            "release_architectures": "release architecture resource assertion",
            "windows_legacy_targets": "legacy Windows resource assertion",
            "native installer smoke runtime resources:": "resource-probe evidence line",
        },
        "linux": {
            "verify_row_runtime_resources": "installed CLI resource-probe helper",
            "platforms --json": "installed CLI platform catalog invocation",
            "release_architectures": "release architecture resource assertion",
            "windows_legacy_targets": "legacy Windows resource assertion",
            "native installer smoke runtime resources:": "resource-probe evidence line",
        },
        "macos": {
            "verify_app_runtime_resources": "installed app resource-probe helper",
            "platforms --json": "installed app platform catalog invocation",
            "Contents/MacOS": "installed app executable invocation",
            "Print :LSMinimumSystemVersion": "installed app minimum macOS version inspection",
            'python3 -I "$ROOT/scripts/macos_bundle_version.py" "$app/Contents/Info.plist" "$VERSION"': "installed app release and build versions",
            'verify_app_macos_minimum "$DMG_APP" "DMG verify"': "DMG minimum macOS version check",
            'verify_app_macos_minimum "$PKG_APP" "PKG verify"': "PKG minimum macOS version check",
            '[[ "$minimum" != "14.4.0" ]]': "macOS 14.4 minimum version assertion",
            'pkgutil --expand "$PKG"': "final PKG distribution readback",
            '/usr/bin/lsbom -p f "$PKG_EXPANDED/remote-ops-workspace-component.pkg/Bom"': "PKG component bill of materials",
            'python3 -I "$ROOT/scripts/check_macos_pkg_receipt.py" package': "PKG package metadata and file scope check",
            'pkgutil --pkg-info "$APP_ID"': "installed PKG receipt metadata",
            'pkgutil --files "$APP_ID"': "installed PKG receipt paths",
            'python3 -I "$ROOT/scripts/check_macos_pkg_receipt.py" receipt': "installed PKG receipt-to-BOM comparison",
            'verify_pkg_receipt "PKG verify"': "PKG receipt check after install",
            'verify_pkg_receipt "PKG upgrade"': "PKG receipt check after reinstall",
            'candidate_posix_byte_binding.py bundle': "application bundle byte binding helper",
            'candidate_check_bundle "$DMG_APP" dmg install': "DMG app bundle after install",
            'candidate_check_bundle "$DMG_APP" dmg reinstall': "DMG app bundle after reinstall",
            'candidate_check_bundle "$PKG_APP" pkg install': "PKG app bundle after install",
            'candidate_check_bundle "$PKG_APP" pkg reinstall': "PKG app bundle after reinstall",
            "release_architectures": "release architecture resource assertion",
            "windows_legacy_targets": "legacy Windows resource assertion",
            "native installer smoke runtime resources:": "resource-probe evidence line",
        },
    }.get(platform, {})
    for snippet, label in required_snippets.items():
        if snippet not in text:
            errors.append(
                f"{repo_path(script)} missing {platform} runtime-resource {label}: {snippet}"
            )

    if platform == "macos":
        package_check = text.find('python3 -I "$ROOT/scripts/check_macos_pkg_receipt.py" package')
        first_install = text.find('sudo installer -pkg "$PKG" -target /')
        if not 0 <= package_check < first_install:
            errors.append(f"{repo_path(script)} must check expanded PKG identity and BOM before installation")
        verifier = ROOT / "scripts/check_macos_pkg_receipt.py"
        if not verifier.is_file():
            errors.append(f"macOS PKG receipt verifier missing: {repo_path(verifier)}")
        build_script = ROOT / "scripts" / "make_macos_native.sh"
        build_text = build_script.read_text(encoding="utf-8") if build_script.exists() else ""
        for snippet, label in {
            "sys.argv[1:]": "forwarded installed-app CLI arguments",
            'main(arguments or ["gui"])': "default GUI with explicit CLI probe forwarding",
        }.items():
            if snippet not in build_text:
                errors.append(
                    f"{repo_path(build_script)} missing macOS runtime-resource {label}: {snippet}"
                )
    return errors


def check_linux_smoke_source_binding(script: Path, text: str) -> list[str]:
    errors: list[str] = []
    required_snippets = {
        "--workflow-run-url must be canonical without surrounding whitespace or trailing slash": (
            "workflow run URL canonical validation"
        ),
        "--workflow-run-url must be a GitHub Actions run URL": "workflow run URL format validation",
        'REQUESTED_WORKFLOW_RUN_ID="$WORKFLOW_RUN_URL"': "workflow run id parsing",
        'REQUESTED_WORKFLOW_REPOSITORY="${WORKFLOW_RUN_URL#https://github.com/}"': (
            "workflow repository parsing"
        ),
        "GITHUB_SHA": "GitHub source SHA environment binding",
        "must match --source-head-sha": "source SHA mismatch failure",
        "GITHUB_RUN_ATTEMPT": "GitHub run-attempt environment binding",
        "must match --workflow-run-attempt": "run-attempt mismatch failure",
        "GITHUB_RUN_ID": "GitHub run-id environment binding",
        "GITHUB_REPOSITORY": "GitHub repository environment binding",
        "must match --workflow-run-url": "workflow URL mismatch failure",
        "target $TARGET does not match smoke arch $ARCH": "target/architecture mismatch failure",
        "--builder-evidence is required with --target": "builder evidence requirement",
        "--builder-evidence requires --target": "builder evidence target binding",
        "target $TARGET builder evidence file missing": "builder evidence file existence check",
        "BUILDER_BINDING_TSV": "builder evidence JSON parsing",
        "require_builder_match \"target\"": "builder evidence target match",
        "require_builder_match \"release_tag\"": "builder evidence release match",
        "require_builder_match \"workflow_run_url\"": "builder evidence workflow URL match",
        "require_builder_match \"workflow_run_attempt\"": "builder evidence workflow attempt match",
        "require_builder_match \"source_head_sha\"": "builder evidence source SHA match",
        "require_builder_match \"observed_git_head_sha\"": "builder evidence git HEAD match",
        "require_builder_match \"security_patch_evidence.python_ssl_openssl\"": (
            "builder evidence Python OpenSSL security match"
        ),
        "require_builder_match \"security_patch_evidence.openssl_cli_version\"": (
            "builder evidence OpenSSL CLI security match"
        ),
        "require_builder_value \"security_patch_evidence.security_update_channel\"": (
            "builder evidence security update channel presence"
        ),
        "require_builder_value \"security_patch_evidence.cve_review_reference\"": (
            "builder evidence CVE review reference presence"
        ),
        "require_builder_match \"security_patch_evidence.security_update_channel\"": (
            "builder evidence security update channel match"
        ),
        "require_builder_match \"security_patch_evidence.cve_review_reference\"": (
            "builder evidence CVE review reference match"
        ),
        'SMOKE_SECURITY_UPDATE_CHANNEL="${ROW_LINUX_SECURITY_UPDATE_CHANNEL:-}"': (
            "host security update channel input"
        ),
        'SMOKE_CVE_REVIEW_REFERENCE="${ROW_LINUX_CVE_REVIEW_REFERENCE:-}"': (
            "host CVE review reference input"
        ),
        'if [[ "${ROW_LINUX_CVE_PATCH_REVIEWED:-}" != "true" ]]; then': (
            "explicit host CVE review requirement"
        ),
        "openssl version | tr '[:upper:]' '[:lower:]'": "builder-compatible OpenSSL CLI normalization",
        'SMOKE_OBSERVED_AT_UTC="$(date -u +%Y-%m-%dT%H:%M:%SZ)"': (
            "UTC observation timestamp capture"
        ),
        "SMOKE_WORKFLOW_RUN_ID=\"$REQUESTED_WORKFLOW_RUN_ID\"": "workflow run id reuse in evidence id",
        "native installer smoke builder evidence: $BUILDER_EVIDENCE": "builder evidence path line",
        "native installer smoke host label: $SMOKE_HOST_LABEL": "builder-bound smoke host label",
        "native installer smoke evidence run id: $SMOKE_EVIDENCE_RUN_ID": "builder-bound smoke evidence run id",
        "native installer smoke observed at utc: $SMOKE_OBSERVED_AT_UTC": (
            "UTC observation timestamp evidence line"
        ),
        "native installer smoke security update channel: $SMOKE_SECURITY_UPDATE_CHANNEL": (
            "builder-bound security update channel"
        ),
        "native installer smoke CVE review reference: $SMOKE_CVE_REVIEW_REFERENCE": (
            "builder-bound CVE review reference"
        ),
    }
    for snippet, label in required_snippets.items():
        if snippet not in text:
            errors.append(f"{repo_path(script)} missing Linux smoke {label}: {snippet}")
    return errors


def check_workflow_wiring(config: dict[str, Any], workflow: str) -> list[str]:
    errors: list[str] = []
    for raw_platform in config.get("platforms", {}).values():
        if not isinstance(raw_platform, dict):
            continue
        job_name = str(raw_platform.get("workflow_job", ""))
        script = str(raw_platform.get("script", ""))
        script_variants = {script, script.replace("/", "\\")}
        block = workflow_job_block(workflow, job_name)
        if not block:
            errors.append(f"release workflow missing native smoke job block: {job_name}")
            continue
        build_index = block.find("Build ")
        smoke_index = min((index for item in script_variants if (index := block.find(item)) >= 0), default=-1)
        upload_index = block.find("actions/upload-artifact")
        if smoke_index < 0:
            errors.append(f"{job_name} must run {script}")
            continue
        if build_index < 0 or smoke_index < build_index:
            errors.append(f"{job_name} must run {script} after native build")
        if upload_index < 0 or smoke_index > upload_index:
            errors.append(f"{job_name} must run {script} before artifact upload")
        if "native installer smoke" not in block.lower():
            errors.append(f"{job_name} smoke step name must mention native installer smoke")
    return errors


def check_release_matrix_formats(config: dict[str, Any], matrix: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    configured_formats = formats_by_platform(config)
    native_jobs = (
        matrix.get("default_github_release", {})
        .get("native_jobs", [])
    )
    for raw_job in native_jobs:
        if not isinstance(raw_job, dict):
            continue
        platform = str(raw_job.get("platform", ""))
        job_formats = formats_from_patterns(str(item) for item in raw_job.get("asset_patterns", []))
        smoke_formats = configured_formats.get(platform, set())
        missing = job_formats - smoke_formats
        if missing:
            errors.append(f"{platform} release matrix formats missing smoke coverage: {sorted(missing)}")
    return errors


def check_docs(config: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    docs = {
        "README.md": read("README.md"),
        "docs/PLATFORM_SUPPORT.md": read("docs/PLATFORM_SUPPORT.md"),
        "docs/RELEASE_STRATEGY.md": read("docs/RELEASE_STRATEGY.md"),
        "docs/VERIFYING.md": read("docs/VERIFYING.md"),
    }
    combined = "\n".join(docs.values())
    for snippet in (
        "configs/native_installer_smoke.json",
        "scripts/check_native_installer_smoke.py",
        "install, verify, upgrade and uninstall",
        "installed-artifact runtime-resource probe",
    ):
        if snippet not in combined:
            errors.append(f"native installer smoke docs missing required wording: {snippet}")
    for raw_platform in config.get("platforms", {}).values():
        if not isinstance(raw_platform, dict):
            continue
        script = str(raw_platform.get("script", ""))
        if script not in combined:
            errors.append(f"native installer smoke docs must mention {script}")
    return errors


def formats_by_platform(config: dict[str, Any]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for platform, raw_platform in config.get("platforms", {}).items():
        if not isinstance(raw_platform, dict):
            continue
        result[str(platform)] = {
            str(item.get("format"))
            for item in raw_platform.get("formats", [])
            if isinstance(item, dict)
        }
    return result


def formats_from_patterns(patterns: object) -> set[str]:
    formats: set[str] = set()
    for pattern in patterns:
        for format_name, suffix in FORMAT_SUFFIXES.items():
            if suffix in pattern:
                formats.add(format_name)
    return formats


def load_json(path: Path, errors: list[str]) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append(f"missing {repo_path(path)}")
        return {}
    except json.JSONDecodeError as exc:
        errors.append(f"{repo_path(path)} is not valid JSON: {exc}")
        return {}
    if not isinstance(data, dict):
        errors.append(f"{repo_path(path)} must contain a JSON object")
        return {}
    return data


def require_mapping(parent: dict[str, Any], key: str, errors: list[str]) -> dict[str, Any]:
    value = parent.get(key)
    if not isinstance(value, dict):
        errors.append(f"configs/native_installer_smoke.json {key} must be an object")
        return {}
    return value


def workflow_job_block(workflow: str, job: str) -> str:
    match = re.search(rf"(?ms)^  {re.escape(job)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)", workflow)
    return match.group(1) if match else ""


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def repo_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


if __name__ == "__main__":
    raise SystemExit(main())
