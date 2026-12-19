"""Qualify rollback and retry between signed stock Windows releases or sealed candidates."""

from __future__ import annotations

import argparse
import ctypes as c
import json
import os
import platform
import subprocess
import sys
import zipfile
from contextlib import contextmanager
from ctypes import wintypes as win
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "src")]

from check_release_provenance import (  # noqa: E402
    native_installer_signature_commands,
    normalize_sha,
    normalize_tag,
    verify_platform_signature,
)
from check_signed_windows_msi_upgrade import (  # noqa: E402
    INSTALL_FAILURE,
    INSTALL_USER_EXIT,
    RECEIPT,
    REPOSITORY,
    SCHEMA,
    SOURCE_REF,
    WORKFLOW,
    PackageReference,
    validate_receipt_bytes,
)
from check_windows_private_ntfs import private_fixture  # noqa: E402
from inspect_windows_msi import (  # noqa: E402
    HANDLE,
    INSTALL_PROPERTIES,
    LIMIT,
    ROLLBACK_REQUIRED_MESSAGE,
    STOCK_UPGRADE,
    UILEVEL_NONE,
    Installer,
    confirm,
    fingerprint,
    inspect_registration,
    installed_gui_launcher_sha256,
    require,
    upgrade_properties,
    validate_managed_upgrade,
    validate_package,
    validate_upgrade_rollback,
)
from release_candidate_inventory import GitHubClient  # noqa: E402
from windows_msi_stage_fixture import (  # noqa: E402
    require_same_inputs,
    run_managed_msi,
    update_unstaged_pair,
)
from windows_msi_workspace_recovery import WorkspaceRecovery, locked_launcher  # noqa: E402

from remote_ops_workspace import windows_private_storage as storage  # noqa: E402
from scripts.release_candidate_source import InventoryPointer, materialize_asset  # noqa: E402

ACTION_START = 0x08000000
FATAL_EXIT = 0x00000000
INSTALL_ERROR = 0x01000000
LOG_ERRORS = 1 << (INSTALL_ERROR >> 24)
MAX_REFUSAL_LOG = 256 * 1024
IDCANCEL = 2
INSTALLSTATE_ABSENT = 2


class Cancellation:
    def __init__(self, launcher: Path) -> None:
        self.launcher = launcher
        self.removal_started = False
        self.requested = False
        self.error_before_cancel = False

    def observe(self, action: str) -> int:
        if action == "RemoveExistingProducts":
            self.removal_started = True
        if action == "InstallFiles" and self.removal_started and not self.requested and not self.error_before_cancel:
            try:
                self.launcher.lstat()
            except FileNotFoundError:
                self.requested = True
                return IDCANCEL
        return 0


class UpgradeInstaller(Installer):
    def __init__(self) -> None:
        super().__init__()
        self.callback_type = c.WINFUNCTYPE(c.c_int, c.c_void_p, c.c_uint, HANDLE)
        signatures = {
            "MsiSetExternalUIRecord": (c.c_uint, self.callback_type, win.DWORD, c.c_void_p, c.c_void_p),
            "MsiEnableLogW": (c.c_uint, win.DWORD, win.LPCWSTR, win.DWORD),
            "MsiConfigureProductExW": (c.c_uint, win.LPCWSTR, c.c_int, c.c_int, win.LPCWSTR),
        }
        for name, (result, *arguments) in signatures.items():
            call = getattr(self.dll, name)
            call.argtypes = arguments
            call.restype = result
        self.dll.MsiSetInternalUI(UILEVEL_NONE, None)

    def install(self, path: Path, cancellation: Cancellation | None = None, *, expected_predecessor=None) -> int:
        properties = INSTALL_PROPERTIES if expected_predecessor is None else upgrade_properties(expected_predecessor)
        if cancellation is None:
            return self.dll.MsiInstallProductW(str(path), properties)
        callback_error = None

        @self.callback_type
        def on_action(_context, message, record):
            nonlocal callback_error
            message_type = message & 0xFF000000
            if message_type in (FATAL_EXIT, INSTALL_ERROR) and not cancellation.requested:
                cancellation.error_before_cancel = True
            if message_type != ACTION_START or not record:
                return 0
            try:
                # Field 1 is the action identifier. Field 2 is its description.
                buffer, length = c.create_unicode_buffer(LIMIT), win.DWORD(LIMIT)
                result = self.dll.MsiRecordGetStringW(record, 1, buffer, c.byref(length))
                if result == 0:
                    return cancellation.observe(buffer.value)
            except OSError as exc:
                callback_error = exc
            return 0

        messages = sum(1 << (message >> 24) for message in (FATAL_EXIT, INSTALL_ERROR, ACTION_START))
        confirm(self.dll.MsiSetExternalUIRecord(on_action, messages, None, None), "MsiSetExternalUIRecord")
        try:
            result = self.dll.MsiInstallProductW(str(path), properties)
        finally:
            confirm(self.dll.MsiSetExternalUIRecord(self.callback_type(), 0, None, None),
                    "clear MsiSetExternalUIRecord")
        if callback_error is not None:
            raise callback_error
        return result

    def install_without_rollback(self, path: Path, log: Path) -> tuple[int, bool]:
        confirm(self.dll.MsiEnableLogW(LOG_ERRORS, str(log), 0), "log rollback-disabled upgrade")
        try:
            result = self.dll.MsiInstallProductW(str(path), INSTALL_PROPERTIES + " DISABLEROLLBACK=1")
        finally:
            confirm(self.dll.MsiEnableLogW(0, None, 0), "clear Windows Installer logging")
        with log.open("rb") as stream:
            raw = stream.read(MAX_REFUSAL_LOG + 1)
        require(len(raw) <= MAX_REFUSAL_LOG, "Windows Installer refusal log exceeds its limit")
        matched = any(ROLLBACK_REQUIRED_MESSAGE.encode(encoding) in raw for encoding in ("ascii", "utf-16-le"))
        return result, matched

    def require_no_related_products(self) -> None:
        require(not self.related_products(STOCK_UPGRADE), "expected no installed or advertised stock MSI products")

    def uninstall(self, product_code: str) -> None:
        confirm(self.dll.MsiConfigureProductExW(product_code, 0, INSTALLSTATE_ABSENT, "REBOOT=ReallySuppress"),
                "uninstall exact MSI product")


def hosted_source() -> str:
    require(sys.platform == "win32" and platform.machine() == "AMD64", "requires a native Windows x64 runner")
    required_env = {
        "GITHUB_ACTIONS": "true",
        "RUNNER_ENVIRONMENT": "github-hosted",
        "GITHUB_REPOSITORY": REPOSITORY,
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": SOURCE_REF,
        "GITHUB_WORKFLOW_REF": f"{REPOSITORY}/{WORKFLOW}@{SOURCE_REF}",
    }
    require(all(os.environ.get(key) == value for key, value in required_env.items()),
            "requires the canonical main-branch workflow on a disposable GitHub-hosted runner")
    require(os.environ.get("GITHUB_WORKSPACE") and Path(os.environ["GITHUB_WORKSPACE"]).resolve() == ROOT,
            "hosted Windows upgrade checkout does not match the source root")
    source = normalize_sha(os.environ.get("GITHUB_SHA", ""))
    observed = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, timeout=10).strip()
    require(source == observed, "workflow source differs from the hosted checkout")
    return source


def release_pair(args: argparse.Namespace) -> tuple[tuple[str, str], tuple[str, str]]:
    previous, candidate = (normalize_tag(tag) for tag in (args.previous_tag, args.candidate_tag))
    old_sha, new_sha = (normalize_sha(sha) for sha in (args.previous_sha, args.candidate_sha))
    previous_version, candidate_version = (tuple(map(int, tag[1:].split("."))) for tag in (previous, candidate))
    require(previous_version < candidate_version and old_sha != new_sha, "expected two ordered release tags and distinct commits")
    return (previous, old_sha), (candidate, new_sha)


@contextmanager
def verified_msi(native: Installer, filesystem, directory: Path, tag: str, sha: str, *,
                 candidate=False, inventory: InventoryPointer | None = None):
    if inventory is None:
        path = directory / f"remote-ops-workspace-{tag}-windows-x64.msi"
        subprocess.run(["gh", "release", "download", tag, "--repo", REPOSITORY, "--pattern", path.name,
                        "--dir", str(directory)], check=True, timeout=240)
        source = {"kind": "immutable-release"}
        expected = None
    else:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        require(bool(token), "sealed candidate verification requires a GitHub token")
        client = GitHubClient(REPOSITORY, token, api_url="https://api.github.com")
        path, expected, source = materialize_asset(client, REPOSITORY, directory, tag, sha, inventory, kind="windows-msi")
    held = filesystem.open_file(str(path), read_only=True)
    try:
        digest = fingerprint(path)
        size = path.stat().st_size
        if expected is None:
            subprocess.run([sys.executable, "-I", str(ROOT / "scripts/check_release_provenance.py"),
                            "--asset", str(path), "--repository", REPOSITORY, "--tag", tag,
                            "--sha", sha, "--verify-platform-signature"], check=True, timeout=300)
        else:
            require(digest == expected["sha256"] and size == expected["size"],
                    "locked MSI does not match the sealed candidate inventory")
            verify_platform_signature(native_installer_signature_commands(path, registered_sdk=True))
        package = native.inspect(path, require_transactional_upgrade=candidate)
        validate_package(package, "x64", tag[1:])
        package.update({"gui_launcher_payload_sha256": None, **native.launcher_payload_digests(path)})
        require(not candidate or package["gui_launcher_payload_sha256"] is not None,
                "Signed Windows x64 candidate is missing its GUI launcher payload")
        require(fingerprint(path) == digest, "Windows MSI changed during provenance and identity verification")
        yield path, {**package, "sha256": digest, "size_bytes": size, "release_tag": tag, "release_sha": sha,
                     "name_on_release": path.name, "source": source}
    finally:
        filesystem.close(held)


def launcher_snapshot(native: Installer, filesystem: storage._Native, package: dict, expected: Path, home: Path) -> dict:
    registration = inspect_registration(native, package, "installed")
    path = Path(registration["row_path"])
    require(path == expected and path.resolve(strict=True) == expected, "MSI launcher is outside stock Program Files")
    digest = package["launcher_payload_sha256"]
    with locked_launcher(filesystem, path, digest):
        env = os.environ.copy()
        env["ROW_HOME"] = str(home)
        output = subprocess.check_output([str(path), "--version"], cwd=home, env=env, text=True, timeout=60).strip()
        require(output == f"remote-ops-workspace {package['version']}", "registered MSI launcher version differs")
    gui = installed_gui_launcher_sha256(path, package.get("gui_launcher_payload_sha256"))
    return {**registration, "row_path": "Program Files/Remote Ops Workspace/bin/row.exe", "launcher_sha256": digest,
            "gui_launcher_sha256": gui}


def exercise(native: UpgradeInstaller, previous: tuple[Path, dict], candidate: tuple[Path, dict],
             launcher: Path, recovery: WorkspaceRecovery, report: dict, save, *, filesystem: storage._Native,
             update) -> None:
    old_path, old = previous
    new_path, new = candidate
    home = recovery.home
    gui_launcher = launcher.with_name("row-gui.exe")
    require(old["product_code"] != new["product_code"] and old["package_code"] != new["package_code"],
            "major upgrade requires distinct ProductCode and PackageCode values")
    validate_upgrade_rollback(new["upgrade_sequence"], new["disable_rollback"])
    validate_managed_upgrade(new.get("major_upgrade"))
    native.require_no_related_products()
    for directory in (launcher.parents[1], Path(os.environ["LOCALAPPDATA"]) / "Remote Ops Workspace"):
        require(not os.path.lexists(directory), "Windows MSI drill refuses a preexisting stock install directory")

    def run_checked(path: Path, package: dict, operation):
        require(fingerprint(path) == package["sha256"], "MSI bytes changed before execution")
        result = operation(path)
        require(fingerprint(path) == package["sha256"], "MSI bytes changed during execution")
        return result

    report["phase"] = "install-previous"
    save()
    confirm(run_checked(old_path, old, native.install), "install previous signed MSI")
    before = launcher_snapshot(native, filesystem, old, launcher, home)
    inspect_registration(native, new, "absent")
    report.update(phase="backup-previous-workspace", previous_installed=before)
    save()
    recovery.seed_and_backup(launcher, before["launcher_sha256"])
    report["phase"] = "refuse-upgrade-without-rollback"
    save()
    with TemporaryDirectory(prefix="rollback-refusal-", dir=new_path.parent) as directory:
        log = Path(directory) / "installer.log"
        result, refused = run_checked(new_path, new, lambda path: native.install_without_rollback(path, log))
    report["rollback_disabled_upgrade"] = {"exit_code": result, "launch_condition_refused_upgrade": refused}
    save()
    require(result == INSTALL_FAILURE and refused, "rollback-disabled upgrade must fail its rollback launch condition")
    after_refusal = launcher_snapshot(native, filesystem, old, launcher, home)
    inspect_registration(native, new, "absent")
    require(after_refusal == before, "rollback-disabled upgrade changed the exact previous launcher or registration")
    recovery.verify_original(launcher, before["launcher_sha256"])
    report["rollback_disabled_upgrade"].update(previous_preserved=True, candidate_absent=True, workspace_preserved=True)
    report["phase"] = "cancel-upgrade"
    save()

    cancellation = Cancellation(launcher)
    result = run_checked(
        new_path, new, lambda path: native.install(path, cancellation, expected_predecessor=old["product_code"]),
    )
    report["cancellation"] = {"exit_code": result, "removal_started": cancellation.removal_started,
                              "installer_error_before_cancel": cancellation.error_before_cancel,
                              "previous_launcher_absent_at_cancel": cancellation.requested}
    save()
    require(result == INSTALL_USER_EXIT and cancellation.requested,
            "interrupted upgrade must return user exit after removal of the previous launcher")
    restored = launcher_snapshot(native, filesystem, old, launcher, home)
    inspect_registration(native, new, "absent")
    require(restored == before, "cancelled upgrade did not restore the exact previous launcher and registration")
    recovery.verify_original(launcher, before["launcher_sha256"])
    report.update(phase="update-from-empty-stages", previous_restored=restored, candidate_absent_after_cancel=True,
                  original_workspace_preserved_after_cancel=True)
    save()

    applied = update("update")
    report["managed_apply"] = applied
    save()
    require(applied["phase"] == "msi-applied"
            and applied["previous_launcher_sha256"] == before["launcher_sha256"]
            and applied["previous_gui_launcher_sha256"] == before["gui_launcher_sha256"]
            and applied["installed_launcher_sha256"] == new["launcher_payload_sha256"]
            and applied["installed_gui_launcher_sha256"] == new["gui_launcher_payload_sha256"],
            "managed update did not verify the installed candidate")
    report["phase"] = "retry-update-offline"
    save()
    repeated = update("update")
    report["managed_retry"] = repeated
    save()
    require(repeated["phase"] == "msi-already-applied"
            and repeated["installed_launcher_sha256"] == new["launcher_payload_sha256"]
            and repeated["installed_gui_launcher_sha256"] == new["gui_launcher_payload_sha256"],
            "managed update retry did not recognize the exact installed candidate")
    upgraded = launcher_snapshot(native, filesystem, new, launcher, home)
    inspect_registration(native, old, "absent")
    require(upgraded["launcher_sha256"] != before["launcher_sha256"], "successful upgrade retained the previous launcher bytes")
    report.update(phase="restore-pre-upgrade-workspace", candidate_installed=upgraded, previous_absent_after_retry=True)
    save()
    recovery.restore_with_candidate(launcher, upgraded["launcher_sha256"])
    report["phase"] = "uninstall-candidate"
    save()
    native.uninstall(new["product_code"])
    native.require_no_related_products()
    require(not os.path.lexists(launcher) and not os.path.lexists(gui_launcher),
            "candidate launcher remains after uninstall")
    report["phase"] = "reinstall-predecessor"
    save()
    confirm(run_checked(old_path, old, native.install), "reinstall exact previous signed MSI")
    rolled_back = launcher_snapshot(native, filesystem, old, launcher, recovery.restored)
    inspect_registration(native, new, "absent")
    require(rolled_back == before, "reinstalled predecessor differs from the original signed launcher and registration")
    report.update(phase="preflight-retained-stages", previous_reinstalled=rolled_back)
    save()
    preflight = update("preflight")
    report["managed_preflight"] = preflight
    save()
    require(preflight["phase"] == "msi-preflight-passed"
            and preflight["previous_launcher_sha256"] == before["launcher_sha256"]
            and preflight["previous_gui_launcher_sha256"] == before["gui_launcher_sha256"],
            "managed preflight did not verify the reinstalled predecessor")
    report["phase"] = "verify-restored-workspace"
    save()
    report.update(phase="uninstall-predecessor",
                  workspace_recovery=recovery.verify_restored(launcher, before["launcher_sha256"]))
    save()
    native.uninstall(old["product_code"])
    native.require_no_related_products()
    require(not os.path.lexists(launcher) and not os.path.lexists(gui_launcher),
            "previous launcher remains after final uninstall")
    report.update(phase="complete", status="passed", stock_products_absent_after_uninstall=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("previous-tag", "previous-sha", "candidate-tag", "candidate-sha"):
        parser.add_argument("--" + name, required=True)
    for name in ("previous-inventory", "candidate-inventory"):
        parser.add_argument("--" + name, type=InventoryPointer.parse, metavar="COORDINATES",
                            help="use an attested candidate with RUN_ID ARTIFACT_ID sha256:DIGEST")
    args = parser.parse_args()
    try:
        source = hosted_source()
        previous_ref, candidate_ref = release_pair(args)
        output = ROOT / RECEIPT
        output.parent.mkdir(parents=True, exist_ok=True)
        require(not os.path.lexists(output), "Windows MSI drill refuses to overwrite an existing receipt")
        report = {"schema": SCHEMA, "status": "failed", "phase": "verify-release-assets",
                  "source_commit": source, "run_id": os.environ["GITHUB_RUN_ID"],
                  "run_attempt": os.environ["GITHUB_RUN_ATTEMPT"], "target": "windows-x64"}

        def publish(raw: bytes) -> None:
            temporary = output.with_suffix(".tmp")
            temporary.write_bytes(raw)
            temporary.replace(output)

        def save() -> None:
            require(report["status"] == "failed", "only failed progress can be saved before validation")
            publish((json.dumps(report, indent=2) + "\n").encode("utf-8"))

        save()
        native = UpgradeInstaller()
        filesystem = storage._Native()
        launcher = Path(os.environ["ProgramFiles"]) / "Remote Ops Workspace/bin/row.exe"
        with TemporaryDirectory(prefix="row-signed-msi-", dir=os.environ["RUNNER_TEMP"]) as directory:
            staging = Path(directory)
            with (
                verified_msi(native, filesystem, staging, *previous_ref, inventory=args.previous_inventory) as previous,
                verified_msi(native, filesystem, staging, *candidate_ref, candidate=True,
                             inventory=args.candidate_inventory) as candidate,
            ):
                for name in ("GH_TOKEN", "GITHUB_TOKEN"):
                    os.environ.pop(name, None)
                old = PackageReference(*previous_ref, previous[1]["sha256"])
                new = PackageReference(*candidate_ref, candidate[1]["sha256"])
                report.update(previous=previous[1], candidate=candidate[1], input_read_only_sharing_held=True)
                report["phase"] = "prepare-managed-update"
                save()
                parent = Path(filesystem.known_folder("local"))
                with private_fixture(storage, filesystem, parent, "row-msi-stage-") as root:
                    recovery = WorkspaceRecovery(root / "workspace-recovery", storage=filesystem)
                    arguments = None

                    def update(action: str) -> dict:
                        nonlocal arguments
                        if arguments is None:
                            require(action == "update", "first managed operation must stage and apply the update")
                            arguments, staging_report, result = update_unstaged_pair(
                                root, recovery.home, previous, candidate,
                            )
                            report["managed_staging"] = staging_report
                        else:
                            result = run_managed_msi(recovery.home, action, arguments)
                        require_same_inputs(result, report["managed_staging"], previous[1], candidate[1])
                        return result

                    exercise(native, previous, candidate, launcher, recovery, report, save,
                             filesystem=filesystem, update=update)
        # Keep the failed checkpoint until cleanup and validation both succeed.
        raw = (json.dumps(report, indent=2) + "\n").encode("utf-8")
        invocation = validate_receipt_bytes(
            raw, source, old, new, require_automatic_update=True, require_current_receipt=True,
        )
        require(str(invocation.run_id) == os.environ["GITHUB_RUN_ID"]
                and str(invocation.attempt) == os.environ["GITHUB_RUN_ATTEMPT"],
                "receipt belongs to a different qualification attempt")
        publish(raw)
    except (KeyError, OSError, RuntimeError, subprocess.SubprocessError, ValueError, zipfile.BadZipFile) as exc:
        print(f"Windows MSI upgrade qualification: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
