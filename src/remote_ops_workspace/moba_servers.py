from __future__ import annotations

import hashlib
import hmac
import importlib.util
import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast
from uuid import uuid4

from . import command_safety as safe
from .embedded_cron import (
    CRON_STOP_TIMEOUT,
    change_cron_phase,
    cron_worker_lease_held,
    default_crontab_path,
    prepare_crontab,
    uses_cron_worker_lease,
    wait_for_cron_ready,
)
from .file_safety import write_json_atomic
from .paths import ensure_data_dir
from .process_launch import popen_hidden
from .process_status import (
    ProcessIdentityError,
    process_is_running,
    reap_exited_owned_process,
    recorded_process_is_running,
    register_process,
    terminate_owned_process,
    terminate_recorded_process,
)
from .state_lock import DEFAULT_LOCK_TIMEOUT_SECONDS, exclusive_file_lock

WhichResolver = Callable[[str], str | None]
PidProbe = Callable[[int], bool]
ProcessTerminator = Callable[[int], None]
SERVER_RUNTIME_DIR_ENV = "ROW_SERVER_RUNTIME_DIR"
_FILE_SERVER_READY_ENV = "ROW_FILE_SERVER_READY_PATH"
_FILE_SERVER_STARTUP_SECONDS = 10
SERVER_RUNTIME_BUNDLE_SCHEMA = "row.moba-servers.runtime-bundle.v1"
SERVER_RUNTIME_MANIFEST_NAME = "servers-runtime.json"
SERVER_OPENSSH_HELPER_DIR = "linux/openssh/libexec"
SERVER_OPENSSH_HELPERS = ("sshd-session", "sshd-auth")
SERVER_RUNTIME_MAX_BYTES = 128 * 1024 * 1024
SERVER_RELEASE_EVIDENCE_SCHEMA = "row.moba-servers.release-evidence.v1"
SERVER_POLICY_SCHEMA = "row.moba-servers.policy.v1"
SERVER_GUI_CONFIG_SCHEMA = "row.moba-servers.gui-config-surface.v1"

SERVER_DEFAULT_PORTS: dict[str, int] = {
    "http": 8080,
    "ftp": 2121,
    "tftp": 6969,
    "ssh": 2222,
    "sftp": 2222,
    "telnet": 2323,
    "vnc": 5901,
    "nfs": 2049,
}
# The v1 release evidence contract covers the eight network protocols above.
# Cron is a scheduler; its lifecycle record has no network endpoint.
SERVER_CONTROL_PORTS = {**SERVER_DEFAULT_PORTS, "cron": 0, "iperf": 5001}

FILE_ROOT_SERVICES = {"http", "ftp", "tftp"}
AUTH_CAPABLE_SERVICES = {"ftp", "ssh", "sftp", "telnet", "vnc", "nfs"}


@dataclass(slots=True)
class MobaEmbeddedServerRuntime:
    key: str
    label: str
    service: str
    executable: str
    available: bool
    bundled: bool
    builtin: bool
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "service": self.service,
            "executable": self.executable,
            "available": self.available,
            "bundled": self.bundled,
            "builtin": self.builtin,
            "notes": self.notes,
        }


@dataclass(slots=True)
class MobaEmbeddedServerServiceStatus:
    key: str
    label: str
    default_port: int
    available: bool
    startable: bool
    selected_runtime: str
    runtimes: tuple[MobaEmbeddedServerRuntime, ...]
    lifecycle: MobaEmbeddedServerLifecycleRecord | None
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "default_port": self.default_port,
            "available": self.available,
            "startable": self.startable,
            "selected_runtime": self.selected_runtime,
            "runtimes": [runtime.to_dict() for runtime in self.runtimes],
            "lifecycle": self.lifecycle.to_dict() if self.lifecycle else None,
            "notes": self.notes,
        }


@dataclass(slots=True)
class MobaEmbeddedServerSuiteStatus:
    system: str
    services: tuple[MobaEmbeddedServerServiceStatus, ...]
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "system": self.system,
            "services": [service.to_dict() for service in self.services],
            "notes": self.notes,
        }


@dataclass(slots=True)
class MobaEmbeddedServerRuntimeStatus:
    system: str
    roots: tuple[str, ...]
    packaged_available: bool
    service_coverage: dict[str, bool]
    runtimes: tuple[MobaEmbeddedServerRuntime, ...]
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "system": self.system,
            "roots": list(self.roots),
            "packaged_available": self.packaged_available,
            "service_coverage": self.service_coverage,
            "runtimes": [runtime.to_dict() for runtime in self.runtimes],
            "notes": self.notes,
        }


@dataclass(slots=True)
class MobaEmbeddedServerRuntimeBundlePlan:
    schema: str
    out_dir: str
    system: str
    release_target: str
    service: str
    runtime_key: str
    runtime_label: str
    source_path: str
    executable_name: str
    target_executable: str
    manifest_path: str
    allow_placeholder: bool
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "out_dir": self.out_dir,
            "system": self.system,
            "release_target": self.release_target,
            "service": self.service,
            "runtime_key": self.runtime_key,
            "runtime_label": self.runtime_label,
            "source_path": self.source_path,
            "executable_name": self.executable_name,
            "target_executable": self.target_executable,
            "manifest_path": self.manifest_path,
            "allow_placeholder": self.allow_placeholder,
            "notes": self.notes,
        }


@dataclass(slots=True)
class MobaEmbeddedServerRuntimeBundleResult:
    plan: MobaEmbeddedServerRuntimeBundlePlan
    root: str
    executable_path: str
    manifest_path: str
    runtime_sha256: str
    files: tuple[str, ...]
    placeholder: bool
    runtime_status: MobaEmbeddedServerRuntimeStatus
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan": self.plan.to_dict(),
            "root": self.root,
            "executable_path": self.executable_path,
            "manifest_path": self.manifest_path,
            "runtime_sha256": self.runtime_sha256,
            "files": list(self.files),
            "placeholder": self.placeholder,
            "runtime_status": self.runtime_status.to_dict(),
            "notes": self.notes,
        }


@dataclass(slots=True)
class MobaEmbeddedServerConfigPlan:
    schema: str
    service: str
    host: str
    port: int
    root: str
    hardening_profile: str
    auth_required: bool
    tls_required: bool
    public_bind_allowed: bool
    settings: dict[str, Any]
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "service": self.service,
            "host": self.host,
            "port": self.port,
            "root": self.root,
            "hardening_profile": self.hardening_profile,
            "auth_required": self.auth_required,
            "tls_required": self.tls_required,
            "public_bind_allowed": self.public_bind_allowed,
            "settings": self.settings,
            "notes": self.notes,
        }


@dataclass(slots=True)
class MobaEmbeddedServerGuiConfigRow:
    service: str
    label: str
    status: str
    default_port: int
    selected_runtime: str
    runtime_available: bool
    packaged_runtime: bool
    lifecycle_state: str
    root_required: bool
    hardening_profile: str
    auth_required: bool
    tls_required: bool
    config_action: str
    start_action: str
    stop_action: str
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "service": self.service,
            "label": self.label,
            "status": self.status,
            "default_port": self.default_port,
            "selected_runtime": self.selected_runtime,
            "runtime_available": self.runtime_available,
            "packaged_runtime": self.packaged_runtime,
            "lifecycle_state": self.lifecycle_state,
            "root_required": self.root_required,
            "hardening_profile": self.hardening_profile,
            "auth_required": self.auth_required,
            "tls_required": self.tls_required,
            "config_action": self.config_action,
            "start_action": self.start_action,
            "stop_action": self.stop_action,
            "notes": self.notes,
        }


@dataclass(slots=True)
class MobaEmbeddedServerGuiConfigSurface:
    schema: str
    system: str
    title: str
    selected_service: str
    selected_config: MobaEmbeddedServerConfigPlan
    rows: tuple[MobaEmbeddedServerGuiConfigRow, ...]
    runtime_roots: tuple[str, ...]
    packaged_available: bool
    packaged_service_count: int
    gui_controls: tuple[str, ...]
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "system": self.system,
            "title": self.title,
            "selected_service": self.selected_service,
            "selected_config": self.selected_config.to_dict(),
            "rows": [row.to_dict() for row in self.rows],
            "runtime_roots": list(self.runtime_roots),
            "packaged_available": self.packaged_available,
            "packaged_service_count": self.packaged_service_count,
            "gui_controls": list(self.gui_controls),
            "notes": self.notes,
        }


@dataclass(slots=True)
class MobaEmbeddedServerPlan:
    service: str
    label: str
    host: str
    port: int
    root: str
    command: list[str]
    runtime: MobaEmbeddedServerRuntime
    environment: dict[str, str]
    public_bind: bool
    notes: list[str]

    def printable(self) -> str:
        return " ".join(safe.argv_list(self.command, "embedded server command"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "service": self.service,
            "label": self.label,
            "host": self.host,
            "port": self.port,
            "root": self.root,
            "command": self.command,
            "runtime": self.runtime.to_dict(),
            "environment": self.environment,
            "public_bind": self.public_bind,
            "notes": self.notes,
        }


@dataclass(slots=True)
class MobaEmbeddedServerReleaseEvidenceValidation:
    evidence_path: str
    assets_dir: str
    passed: bool
    errors: list[str]
    warnings: list[str]
    summary: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_path": self.evidence_path,
            "assets_dir": self.assets_dir,
            "passed": self.passed,
            "errors": self.errors,
            "warnings": self.warnings,
            "summary": self.summary,
        }


@dataclass(slots=True)
class MobaEmbeddedServerLifecycleRecord:
    service: str
    host: str
    port: int
    runtime_key: str
    command: list[str]
    state: str
    pid: int | None = None
    started_at: str = ""
    stopped_at: str = ""
    dry_run: bool = False
    state_path: str = ""
    running: bool = False
    process_identity: dict[str, Any] | None = None
    cron_generation: str = ""

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        state_path: Path | None = None,
        running: bool | None = None,
    ) -> MobaEmbeddedServerLifecycleRecord:
        pid_value = data.get("pid")
        pid = int(str(pid_value)) if pid_value not in (None, "") else None
        service = _service_key(str(data.get("service") or "http"))
        return cls(
            service=service,
            host="" if service == "cron" else safe.host(str(data.get("host") or "127.0.0.1"), "server bind host"),
            port=0 if service == "cron" else safe.port(int(data.get("port") or SERVER_DEFAULT_PORTS["http"]), "server port"),
            runtime_key=safe.option_value(str(data.get("runtime_key") or "unknown"), "server runtime key"),
            command=safe.argv_list([str(item) for item in data.get("command", [])], "embedded server command"),
            state=safe.option_value(str(data.get("state") or "unknown"), "embedded server state"),
            pid=pid,
            started_at=safe.clean_text(str(data.get("started_at") or ""), "started_at", allow_empty=True),
            stopped_at=safe.clean_text(str(data.get("stopped_at") or ""), "stopped_at", allow_empty=True),
            dry_run=bool(data.get("dry_run", False)),
            state_path=str(state_path or data.get("state_path") or ""),
            running=bool(running) if running is not None else bool(data.get("running", False)),
            process_identity=_record_process_identity(data),
            cron_generation=str(data.get("cron_generation") or "") if service == "cron" else "",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "service": self.service,
            "host": self.host,
            "port": self.port,
            "runtime_key": self.runtime_key,
            "command": self.command,
            "state": self.state,
            "pid": self.pid,
            "started_at": self.started_at,
            "stopped_at": self.stopped_at,
            "dry_run": self.dry_run,
            "state_path": self.state_path,
            "running": self.running,
            "process_identity": self.process_identity,
            **({"cron_generation": self.cron_generation} if self.cron_generation else {}),
        }


def build_moba_server_suite_status(
    *,
    system: str | None = None,
    which: WhichResolver = shutil.which,
    packaged_roots: Iterable[Path] | None = None,
    state_dir: Path | None = None,
    pid_probe: PidProbe | None = None,
) -> MobaEmbeddedServerSuiteStatus:
    system_key = safe.option_value(system or platform.system(), "system").lower()
    services = tuple(
        _service_status(
            service,
            system=system_key,
            which=which,
            packaged_roots=packaged_roots,
            state_dir=state_dir,
            pid_probe=pid_probe,
        )
        for service in SERVER_CONTROL_PORTS
    )
    notes = [
        "The embedded server suite includes built-in HTTP, optional Python FTP support and local daemon adapters.",
        "Full proprietary parity still needs bundled, release-tested daemon binaries and per-service hardening.",
    ]
    return MobaEmbeddedServerSuiteStatus(system=system_key, services=services, notes=notes)


def discover_moba_server_runtimes(
    service: str,
    *,
    system: str | None = None,
    which: WhichResolver = shutil.which,
    packaged_roots: Iterable[Path] | None = None,
) -> tuple[MobaEmbeddedServerRuntime, ...]:
    service_key = _service_key(service)
    system_key = safe.option_value(system or platform.system(), "system").lower()
    packaged = discover_packaged_moba_server_runtimes(service_key, system=system_key, roots=packaged_roots)
    runtimes: list[MobaEmbeddedServerRuntime] = []
    for key, label, executable, bundled, builtin, notes in _runtime_definitions(service_key, system_key):
        resolved: str | None
        if key == "pyftpdlib":
            resolved = sys.executable
            available = importlib.util.find_spec("pyftpdlib") is not None
            builtin = available and bool(getattr(sys, "frozen", False))
        elif builtin and executable == "python":
            resolved = sys.executable
            available = bool(sys.executable)
        else:
            if system_key == "linux" and key == "nfsd":
                resolved = which("rpc.nfsd") or which(executable)
            elif system_key == "linux" and key == "telnetd":
                resolved = which(executable) or which("in.telnetd")
            else:
                resolved = which(executable)
            available = resolved is not None
        runtimes.append(
            MobaEmbeddedServerRuntime(
                key=key,
                label=label,
                service=service_key,
                executable=resolved or executable,
                available=available,
                bundled=bundled,
                builtin=builtin,
                notes=list(notes),
            )
        )
    return (*packaged, *tuple(runtimes))


def build_moba_server_runtime_status(
    *,
    system: str | None = None,
    roots: Iterable[Path] | None = None,
) -> MobaEmbeddedServerRuntimeStatus:
    system_key = safe.option_value(system or platform.system(), "system").lower()
    resolved_roots = moba_server_runtime_roots(roots)
    runtimes = tuple(
        runtime
        for service in SERVER_CONTROL_PORTS
        for runtime in discover_packaged_moba_server_runtimes(service, system=system_key, roots=resolved_roots)
    )
    coverage = {service: any(runtime.service == service and runtime.available for runtime in runtimes) for service in SERVER_CONTROL_PORTS}
    notes = [
        f"Scanned {len(resolved_roots)} embedded server runtime root(s).",
        f"Set {SERVER_RUNTIME_DIR_ENV} to a release-owned daemon runtime directory to prefer packaged server binaries.",
    ]
    if all(coverage.values()):
        notes.append("Packaged daemon runtime coverage is present for every embedded server service.")
    elif any(coverage.values()):
        missing = ", ".join(service for service, available in coverage.items() if not available)
        notes.append(f"Packaged daemon runtime coverage is partial; missing: {missing}.")
    else:
        notes.append("No packaged daemon runtimes were found; ROW will fall back to built-in/host adapters.")
    return MobaEmbeddedServerRuntimeStatus(
        system=system_key,
        roots=tuple(str(root) for root in resolved_roots),
        packaged_available=any(coverage.values()),
        service_coverage=coverage,
        runtimes=runtimes,
        notes=notes,
    )


def build_moba_server_runtime_bundle_plan(
    out_dir: Path,
    service: str,
    *,
    runtime_key: str | None = None,
    source_path: Path | None = None,
    system: str | None = None,
    release_target: str = "local-bundle",
    executable_name: str | None = None,
    allow_placeholder: bool = False,
) -> MobaEmbeddedServerRuntimeBundlePlan:
    service_key = _service_key(service)
    if service_key == "cron":
        raise ValueError("Cron uses the built-in ROW scheduler")
    system_key = safe.option_value(system or platform.system(), "system").lower()
    key, label, default_executable, _bundled, _builtin, _notes = _runtime_definition_by_key(
        service_key,
        system_key,
        runtime_key,
    )
    root = Path(out_dir).expanduser()
    packaged_name = executable_name or _packaged_daemon_executable_name(system_key, default_executable)
    target = root / system_key / service_key / "bin" / _safe_executable_name(packaged_name)
    manifest_path = root / SERVER_RUNTIME_MANIFEST_NAME
    notes = [
        "Bundle plan writes a release-owned embedded-server daemon layout discoverable through ROW_SERVER_RUNTIME_DIR.",
        "Production parity should use real daemon binaries supplied by the release build; placeholders are only for local contract rehearsal.",
    ]
    if allow_placeholder:
        notes.append("Placeholder daemon generation is enabled; replace it with a real daemon binary before claiming full parity.")
    return MobaEmbeddedServerRuntimeBundlePlan(
        schema=SERVER_RUNTIME_BUNDLE_SCHEMA,
        out_dir=str(root),
        system=system_key,
        release_target=safe.clean_text(release_target, "release target"),
        service=service_key,
        runtime_key=key,
        runtime_label=label,
        source_path=str(source_path.expanduser()) if source_path is not None else "",
        executable_name=packaged_name,
        target_executable=str(target),
        manifest_path=str(manifest_path),
        allow_placeholder=bool(allow_placeholder),
        notes=notes,
    )


def write_moba_server_runtime_bundle(
    plan: MobaEmbeddedServerRuntimeBundlePlan,
) -> MobaEmbeddedServerRuntimeBundleResult:
    if plan.schema != SERVER_RUNTIME_BUNDLE_SCHEMA:
        raise ValueError(f"embedded server runtime bundle plan schema must be {SERVER_RUNTIME_BUNDLE_SCHEMA}")
    root = Path(plan.out_dir)
    target = Path(plan.target_executable)
    target.parent.mkdir(parents=True, exist_ok=True)
    placeholder = False
    if plan.source_path:
        source = Path(plan.source_path).expanduser()
        if not source.is_file():
            raise ValueError(f"embedded server daemon source is missing: {source}")
        shutil.copy2(source, target)
    elif plan.allow_placeholder:
        placeholder = True
        target.write_text(
            "\n".join(
                [
                    "#!/usr/bin/env sh",
                    f"echo 'ROW packaged embedded server placeholder: {plan.service}/{plan.runtime_key}'",
                    "",
                ]
            ),
            encoding="utf-8",
        )
    else:
        raise ValueError("embedded server daemon source is required unless --allow-placeholder is explicitly set")
    _chmod_executable(target)
    runtime_sha256 = _sha256_file(target)
    manifest_path = Path(plan.manifest_path)
    service_record = {
        "service": plan.service,
        "runtime": {
            "key": plan.runtime_key,
            "label": plan.runtime_label,
            "source": "packaged",
            "bundled": True,
            "executable": _relative_to_root(target, root),
            "sha256": runtime_sha256,
            "placeholder": placeholder,
        },
    }
    manifest = _merged_server_runtime_manifest(
        manifest_path,
        release_target=plan.release_target,
        system=plan.system,
        service_record=service_record,
    )
    write_json_atomic(manifest_path, manifest, private=False)
    runtime_status = build_moba_server_runtime_status(system=plan.system, roots=[root])
    notes = list(plan.notes)
    if placeholder:
        notes.append("Placeholder daemon requires replacement before full MobaXterm embedded server parity.")
    if not runtime_status.service_coverage.get(plan.service, False):
        notes.append("Packaged daemon was written but was not discovered by runtime-status; check service/runtime layout.")
    return MobaEmbeddedServerRuntimeBundleResult(
        plan=plan,
        root=str(root),
        executable_path=str(target),
        manifest_path=str(manifest_path),
        runtime_sha256=runtime_sha256,
        files=(_relative_to_root(target, root), _relative_to_root(manifest_path, root)),
        placeholder=placeholder,
        runtime_status=runtime_status,
        notes=notes,
    )


def discover_packaged_moba_server_runtimes(
    service: str,
    *,
    system: str | None = None,
    roots: Iterable[Path] | None = None,
) -> tuple[MobaEmbeddedServerRuntime, ...]:
    service_key = _service_key(service)
    if service_key == "cron":
        return ()
    system_key = safe.option_value(system or platform.system(), "system").lower()
    found: list[MobaEmbeddedServerRuntime] = []
    for root in moba_server_runtime_roots(roots):
        for key, label, executable, _bundled, builtin, notes in _runtime_definitions(service_key, system_key):
            for candidate_path in _packaged_daemon_paths(root, system_key, service_key, key, executable):
                if candidate_path.is_file():
                    found.append(
                        MobaEmbeddedServerRuntime(
                            key=key,
                            label=label,
                            service=service_key,
                            executable=str(candidate_path),
                            available=True,
                            bundled=True,
                            builtin=builtin,
                            notes=[
                                f"Release-packaged daemon runtime from {root}.",
                                *notes,
                            ],
                        )
                    )
                    break
    return tuple(found)


def moba_server_runtime_roots(roots: Iterable[Path] | None = None) -> tuple[Path, ...]:
    raw_roots: list[Path] = []
    if roots is not None:
        raw_roots.extend(Path(root) for root in roots)
    env_value = os.environ.get(SERVER_RUNTIME_DIR_ENV, "")
    if env_value:
        raw_roots.extend(Path(part) for part in env_value.split(os.pathsep) if part)
    executable_dir = Path(sys.executable).resolve().parent
    frozen = getattr(sys, "frozen", False)
    if sys.platform == "linux" and frozen:
        installed_root = executable_dir.parent / "lib" / "remote-ops-workspace" / "servers"
        if (installed_root / SERVER_RUNTIME_MANIFEST_NAME).is_file():
            raw_roots.append(installed_root)
    raw_roots.extend((executable_dir / "servers", executable_dir / "runtimes" / "servers"))
    if not frozen:
        raw_roots.append(Path(__file__).resolve().parents[2] / "vendor" / "servers")
    seen: set[str] = set()
    resolved: list[Path] = []
    for root in raw_roots:
        expanded = root.expanduser()
        key = str(expanded.resolve()) if expanded.exists() else str(expanded)
        if key in seen:
            continue
        seen.add(key)
        resolved.append(expanded)
    return tuple(resolved)


def build_moba_server_plan(
    service: str,
    *,
    host: str = "127.0.0.1",
    port: int | None = None,
    root: Path | str | None = None,
    allow_public_bind: bool = False,
    system: str | None = None,
    which: WhichResolver = shutil.which,
    packaged_roots: Iterable[Path] | None = None,
    require_tls: bool = False,
    hardening_profile: str = "loopback-private",
    crontab: Path | None = None,
    iperf_version: int | None = None,
) -> MobaEmbeddedServerPlan:
    service_key = _service_key(service)
    system_key = safe.option_value(system or platform.system(), "system").lower()
    resolved_root = _resolve_root(service_key, root)
    config = build_moba_server_config_plan(
        service_key, host=host, port=port, root=resolved_root,
        hardening_profile=hardening_profile, require_tls=require_tls,
        allow_public_bind=allow_public_bind, crontab=crontab, iperf_version=iperf_version,
    )
    host, resolved_port = config.host, config.port
    runtimes = discover_moba_server_runtimes(
        service_key,
        system=system_key,
        which=which,
        packaged_roots=packaged_roots,
    )
    if service_key == "iperf":
        runtimes = tuple(item for item in runtimes if item.key == f"iperf{config.settings['iperf_version']}")
    runtime = _select_runtime(runtimes)
    if service_key == "cron":
        command = [*(_frozen_server_command("cron", "Cron") if getattr(sys, "frozen", False)
                     else [sys.executable, "-m", "remote_ops_workspace", "servers", "_cron-runtime"]),
                   "--crontab", config.settings["crontab"]]
    else:
        command = _runtime_command(runtime, host, resolved_port, resolved_root)
    notes = _plan_notes(service_key, runtime, host, resolved_root)
    environment = {"ROW_SERVER_SERVICE": service_key}
    environment["ROW_SERVER_AUTH_REQUIRED"] = "1" if config.auth_required else "0"
    environment["ROW_SERVER_TLS_REQUIRED"] = "1" if config.tls_required else "0"
    if service_key == "ftp":
        environment["ROW_FTP_TLS_REQUIRED"] = "1" if config.tls_required or not _is_loopback_host(host.lower()) else "0"
        notes.append("FTP requires ROW_FTP_USERNAME and ROW_FTP_PASSWORD; no anonymous account is created. Public binds require TLS certificate/key files.")
    if runtime.key in {"ftpd", "telnetd", "nfsd"}:
        notes.append("This daemon cannot enforce the selected bind/authentication policy through its portable adapter; managed start is refused. Use the generated host-managed configuration and verify its listeners before use.")
    return MobaEmbeddedServerPlan(
        service=service_key,
        label=_service_label(service_key),
        host=host,
        port=resolved_port,
        root=str(resolved_root) if resolved_root else "",
        command=command,
        runtime=runtime,
        environment=environment,
        public_bind=bool(config.settings["network"]["public_bind_active"]),
        notes=notes,
    )


def build_moba_server_config_plan(
    service: str,
    *,
    host: str = "127.0.0.1",
    port: int | None = None,
    root: Path | str | None = None,
    hardening_profile: str = "loopback-private",
    require_auth: bool | None = None,
    require_tls: bool = False,
    allow_public_bind: bool = False,
    crontab: Path | None = None,
    iperf_version: int | None = None,
) -> MobaEmbeddedServerConfigPlan:
    service_key = _service_key(service)
    profile = _hardening_profile(hardening_profile)
    bind_host = validate_server_bind(host, allow_public_bind=allow_public_bind)
    if crontab is not None and service_key != "cron":
        raise ValueError("--crontab applies only to Cron")
    if iperf_version is not None and (service_key != "iperf" or iperf_version not in {2, 3}):
        raise ValueError("--iperf-version must select Iperf 2 or 3")
    if service_key == "cron" and (port not in (None, 0) or allow_public_bind or bind_host != "127.0.0.1" or require_auth or require_tls):
        raise ValueError("Cron runs locally without a network listener or network authentication")
    default_port = 5201 if iperf_version == 3 else SERVER_CONTROL_PORTS[service_key]
    resolved_port = 0 if service_key == "cron" else safe.port(port or default_port, "server port")
    resolved_root = _resolve_root(service_key, root)
    auth_required = bool(require_auth) if require_auth is not None else service_key in AUTH_CAPABLE_SERVICES
    public_bind = not _is_loopback_host(bind_host.lower())
    settings: dict[str, Any] = {
        "bind_host": "" if service_key == "cron" else bind_host,
        "port": resolved_port,
        "service": service_key,
        "root": str(resolved_root) if resolved_root else "",
        "auth": {
            "required": auth_required,
            "source": "external-secret-or-system-account" if auth_required else "disabled",
            "passwords_in_config": False,
        },
        "network": {
            "loopback_default": True,
            "public_bind_allowed": bool(allow_public_bind),
            "public_bind_active": public_bind,
        },
        "transport": {"tls_required": bool(require_tls)},
        "logging": {"audit_events": True, "redact_secrets": True},
    }
    notes = [
        "MobaXterm-style embedded server configuration plan.",
        "Secrets are referenced through external stores or system accounts; generated config does not contain passwords.",
    ]
    if service_key == "cron":
        settings["crontab"] = os.path.abspath((crontab or default_crontab_path()).expanduser())
    if service_key == "iperf":
        settings["iperf_version"] = iperf_version or 2
    if public_bind:
        notes.append("Public bind is active; use only on trusted networks and pair with authentication.")
    if profile == "strict-private":
        if public_bind:
            raise ValueError("strict-private hardening requires a loopback bind host")
        settings["network"]["public_bind_allowed"] = False
        settings["auth"]["required"] = service_key != "cron"
        notes.append("Strict-private hardening restricts network listeners to authenticated loopback connections.")
    if service_key == "ftp":
        settings["auth"] = {
            "required": True, "source": "ROW_FTP_USERNAME/ROW_FTP_PASSWORD environment",
            "passwords_in_config": False, "anonymous": False,
        }
        settings["transport"]["tls_required"] = bool(require_tls or public_bind)
        settings["transport"]["certificate_env"] = "ROW_FTP_TLS_CERT"
        settings["transport"]["private_key_env"] = "ROW_FTP_TLS_KEY"
    if service_key in {"telnet", "nfs"}:
        settings["auth"] = {
            "required": True,
            "source": "system-pam-login" if service_key == "telnet" else "kerberos-rpcsec-gss",
            "passwords_in_config": False,
        }
        settings["execution"] = {
            "mode": "host-managed", "managed_start_supported": False,
            "reason": "portable daemon adapter cannot enforce listener binding and system authentication",
        }
        settings["host_config"] = _host_managed_config(service_key, bind_host, resolved_port)
        notes.append("Generated host-managed settings require an administrator to apply them and verify all auxiliary listeners; ROW does not claim managed lifecycle control.")
    return MobaEmbeddedServerConfigPlan(
        schema=SERVER_POLICY_SCHEMA,
        service=service_key,
        host=settings["bind_host"],
        port=resolved_port,
        root=str(resolved_root) if resolved_root else "",
        hardening_profile=profile,
        auth_required=bool(settings["auth"]["required"]),
        tls_required=bool(settings["transport"]["tls_required"]),
        public_bind_allowed=bool(allow_public_bind),
        settings=settings,
        notes=notes,
    )


def build_moba_server_gui_config_surface(
    *,
    selected_service: str = "http",
    host: str = "127.0.0.1",
    port: int | None = None,
    root: Path | str | None = None,
    hardening_profile: str = "loopback-private",
    require_auth: bool | None = None,
    require_tls: bool = False,
    allow_public_bind: bool = False,
    system: str | None = None,
    which: WhichResolver = shutil.which,
    packaged_roots: Iterable[Path] | None = None,
    state_dir: Path | None = None,
    pid_probe: PidProbe | None = None,
) -> MobaEmbeddedServerGuiConfigSurface:
    service_key = _service_key(selected_service)
    system_key = safe.option_value(system or platform.system(), "system").lower()
    packaged_root_tuple = tuple(packaged_roots) if packaged_roots is not None else None
    suite = build_moba_server_suite_status(
        system=system_key,
        which=which,
        packaged_roots=packaged_root_tuple,
        state_dir=state_dir,
        pid_probe=pid_probe,
    )
    runtime_status = build_moba_server_runtime_status(system=system_key, roots=packaged_root_tuple)
    selected_config = build_moba_server_config_plan(
        service_key,
        host=host,
        port=port,
        root=root,
        hardening_profile=hardening_profile,
        require_auth=require_auth,
        require_tls=require_tls,
        allow_public_bind=allow_public_bind,
    )
    rows = tuple(
        _gui_config_row(
            service,
            hardening_profile=selected_config.hardening_profile,
            require_tls=require_tls,
            root=root,
        )
        for service in suite.services
    )
    notes = [
        "MobaXterm-style embedded server GUI configuration surface.",
        "Rows are backed by the same status, config-plan, start/stop and packaged-runtime contracts used by the CLI.",
        *suite.notes,
        *runtime_status.notes,
    ]
    return MobaEmbeddedServerGuiConfigSurface(
        schema=SERVER_GUI_CONFIG_SCHEMA,
        system=system_key,
        title="Embedded Servers",
        selected_service=service_key,
        selected_config=selected_config,
        rows=rows,
        runtime_roots=runtime_status.roots,
        packaged_available=runtime_status.packaged_available,
        packaged_service_count=sum(1 for available in runtime_status.service_coverage.values() if available),
        gui_controls=("service-table", "configure", "start", "stop", "runtime-status", "evidence-verify"),
        notes=notes,
    )


def validate_moba_server_release_evidence(
    evidence_path: Path,
    *,
    assets_dir: Path | None = None,
) -> MobaEmbeddedServerReleaseEvidenceValidation:
    target_evidence_path = Path(evidence_path)
    root = Path(assets_dir) if assets_dir is not None else target_evidence_path.parent
    errors: list[str] = []
    warnings: list[str] = []
    summary: dict[str, Any] = {
        "schema": "",
        "release_target": "",
        "service_count": 0,
        "client_proof_count": 0,
    }
    try:
        data = json.loads(target_evidence_path.read_text(encoding="utf-8"))
    except OSError as exc:
        errors.append(f"evidence file cannot be read: {exc}")
        data = {}
    except json.JSONDecodeError as exc:
        errors.append(f"evidence file is not valid JSON: {exc}")
        data = {}
    if not isinstance(data, dict):
        errors.append("evidence root must be a JSON object")
        data = {}

    schema = str(data.get("schema") or data.get("schema_version") or "")
    summary["schema"] = schema
    if schema != SERVER_RELEASE_EVIDENCE_SCHEMA:
        errors.append(f"schema must be {SERVER_RELEASE_EVIDENCE_SCHEMA}")
    summary["release_target"] = _required_text(data, "release_target", errors)

    service_entries = data.get("services")
    if not isinstance(service_entries, list):
        errors.append("services must be a list")
        service_entries = []
    summary["service_count"] = len(service_entries)
    covered_services: set[str] = set()
    client_proofs = 0
    for index, raw_service in enumerate(service_entries):
        label = f"services[{index}]"
        if not isinstance(raw_service, dict):
            errors.append(f"{label} must be an object")
            continue
        service_key = _required_text(raw_service, "service", errors, prefix=f"{label}.")
        if service_key:
            try:
                service_key = _service_key(service_key)
                if service_key not in SERVER_DEFAULT_PORTS:
                    raise ValueError(f"{service_key} is outside the v1 eight-service evidence contract")
                covered_services.add(service_key)
            except ValueError as exc:
                errors.append(f"{label}.service is invalid: {exc}")
        runtime = _required_mapping(raw_service, "runtime", errors, prefix=f"{label}.")
        runtime_file = _required_text(runtime, "executable", errors, prefix=f"{label}.runtime.")
        runtime_sha256 = _required_text(runtime, "sha256", errors, prefix=f"{label}.runtime.")
        _validate_asset_hash(runtime_file, runtime_sha256, root, errors, f"{label}.runtime.executable")
        if runtime.get("bundled") is not True:
            errors.append(f"{label}.runtime.bundled must be true")
        policy = _required_mapping(raw_service, "policy", errors, prefix=f"{label}.")
        policy_schema = str(policy.get("schema") or "")
        if policy_schema != SERVER_POLICY_SCHEMA:
            errors.append(f"{label}.policy.schema must be {SERVER_POLICY_SCHEMA}")
        if service_key in AUTH_CAPABLE_SERVICES and policy.get("auth_required") is not True:
            errors.append(f"{label}.policy.auth_required must be true for {service_key}")
        if policy.get("public_bind_allowed") is True and policy.get("auth_required") is not True:
            errors.append(f"{label}.policy public binds require authentication")
        client = _required_mapping(raw_service, "client_test", errors, prefix=f"{label}.")
        if client.get("status") != "passed":
            errors.append(f"{label}.client_test.status must be passed")
        _required_text(client, "command", errors, prefix=f"{label}.client_test.")
        evidence_file = _required_text(client, "evidence_file", errors, prefix=f"{label}.client_test.")
        evidence_sha256 = _required_text(client, "evidence_sha256", errors, prefix=f"{label}.client_test.")
        if _validate_asset_hash(evidence_file, evidence_sha256, root, errors, f"{label}.client_test.evidence_file"):
            client_proofs += 1
    summary["client_proof_count"] = client_proofs
    missing_services = sorted(set(SERVER_DEFAULT_PORTS) - covered_services)
    if missing_services:
        errors.append(f"services missing release evidence for: {', '.join(missing_services)}")

    return MobaEmbeddedServerReleaseEvidenceValidation(
        evidence_path=str(target_evidence_path),
        assets_dir=str(root),
        passed=not errors,
        errors=errors,
        warnings=warnings,
        summary=summary,
    )


def start_moba_server(
    plan: MobaEmbeddedServerPlan,
    *,
    dry_run: bool = False,
    state_dir: Path | None = None,
    popen_factory: Callable[..., Any] | None = None,
    identity_factory: Callable[[Any], dict[str, Any]] | None = None,
    lock_timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
) -> MobaEmbeddedServerLifecycleRecord:
    if plan.runtime.key in {"ftpd", "telnetd", "nfsd"}:
        raise ValueError("managed start refused: this daemon cannot enforce the configured bind/authentication policy; use servers config-plan for host-managed settings")
    safe.argv_list(plan.command, "embedded server command")
    target_state_path = moba_server_state_path(plan.service, state_dir=state_dir)
    if dry_run:
        return MobaEmbeddedServerLifecycleRecord(
            service=plan.service,
            host=plan.host,
            port=plan.port,
            runtime_key=plan.runtime.key,
            command=plan.command,
            state="dry-run",
            dry_run=True,
            state_path=str(target_state_path),
        )
    if not plan.runtime.available:
        raise ValueError(f"embedded server runtime is not available: {plan.runtime.label}")
    verify_packaged_runtime_integrity(plan.runtime)
    if plan.service == "cron":
        prepare_crontab(Path(plan.command[-1]))
    if plan.service == "ftp":
        from .embedded_ftp import validate_ftp_environment

        validate_ftp_environment({**os.environ, **plan.environment})
        if importlib.util.find_spec("pyftpdlib") is None:
            raise ValueError("authenticated FTP requires pyftpdlib in the ROW Python runtime; an external anonymous CLI is not sufficient")
        if plan.environment.get("ROW_FTP_TLS_REQUIRED") == "1" and importlib.util.find_spec("OpenSSL") is None:
            raise ValueError("FTPS requires pyOpenSSL in the ROW Python runtime")
    if plan.environment.get("ROW_SERVER_TLS_REQUIRED") == "1" and plan.service != "ftp":
        raise ValueError("the selected server adapter cannot enforce the required TLS transport; use a host-managed TLS service")
    if plan.environment.get("ROW_SERVER_AUTH_REQUIRED") == "1" and plan.service in {"http", "tftp", "iperf"}:
        raise ValueError("the selected server adapter cannot enforce required authentication; use a host-managed authenticated service")
    if plan.service == "vnc":
        password_file = plan.command[-1] if "-rfbauth" in plan.command else ""
        if plan.runtime.key != "x11vnc" or not password_file or not Path(password_file).is_file():
            raise ValueError("managed VNC requires x11vnc and an existing ROW_VNC_PASSWORD_FILE (created with x11vnc -storepasswd)")
    with exclusive_file_lock(target_state_path, timeout_seconds=lock_timeout_seconds):
        _require_replaceable_server_record(plan.service, state_dir)
        if plan.service == "iperf":
            _require_available_iperf_port(plan.host, plan.port)
        return _start_moba_server_locked(plan, target_state_path, popen_factory, identity_factory)


def _require_available_iperf_port(host: str, port: int) -> None:
    # Older Windows Iperf can stay alive after a collision. Check before
    # spawning it; the native program must acquire the actual listener itself.
    for family, kind, proto, _name, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        with socket.socket(family, kind, proto) as probe:
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                probe.setsockopt(socket.SOL_SOCKET, exclusive, 1)
            try:
                probe.bind(address)
            except OSError as exc:
                raise ValueError(f"Iperf cannot bind {host}:{port}: {exc}") from exc


def signal_file_server_ready() -> None:
    """Notify the managing parent after the built-in listener has bound."""
    marker = os.environ.pop(_FILE_SERVER_READY_ENV, "")
    if marker:
        Path(marker).touch(exist_ok=False)


def _wait_for_file_server_ready(process: Any, marker: Path, plan: MobaEmbeddedServerPlan) -> None:
    deadline = time.monotonic() + _FILE_SERVER_STARTUP_SECONDS
    endpoint = f"{plan.service.upper()} listener on {plan.host}:{plan.port}"
    while True:
        exit_code = process.poll()
        if exit_code is not None:
            raise ValueError(f"{endpoint} exited before becoming ready (status {exit_code})")
        if marker.exists():
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError(f"{endpoint} did not become ready within {_FILE_SERVER_STARTUP_SECONDS:g} seconds")
        time.sleep(min(0.05, remaining))


def _start_moba_server_locked(
    plan: MobaEmbeddedServerPlan,
    target_state_path: Path,
    popen_factory: Callable[..., Any] | None,
    identity_factory: Callable[[Any], dict[str, Any]] | None,
) -> MobaEmbeddedServerLifecycleRecord:
    factory = popen_hidden if popen_factory is None else popen_factory
    environment = dict(os.environ)
    frozen = getattr(sys, "frozen", False)
    if frozen and sys.platform.startswith("linux"):
        # PyInstaller prepends its extraction directory. Restore the caller's
        # search path before a daemon bootloader or host binary enters glibc.
        original = environment.pop("LD_LIBRARY_PATH_ORIG", None)
        if original is None:
            environment.pop("LD_LIBRARY_PATH", None)
        else:
            environment["LD_LIBRARY_PATH"] = original
    environment.update(plan.environment)
    if frozen and plan.runtime.key in {"python-http", "pyftpdlib", "row-cron"}:
        # The server outlives the CLI that starts it. A one-file PyInstaller
        # child needs its own extraction directory after that CLI exits.
        environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    # Managed daemons outlive the CLI. Keep the caller's capture pipes out
    # of the process while preserving the injected factory's existing API.
    streams = {}
    if popen_factory is None or plan.service in {"cron", "iperf"}:
        streams = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    generation = uuid4().hex if plan.service == "cron" else ""
    control = target_state_path.with_suffix(".control")
    if generation:
        change_cron_phase(control, generation, (), "pending")
        environment.update(ROW_CRON_GENERATION=generation, ROW_CRON_CONTROL_FILE=str(control.absolute()))
    process = None
    startup_directory = None
    try:
        if popen_factory is None and plan.runtime.key in {"python-http", "pyftpdlib"}:
            startup_directory = TemporaryDirectory(prefix="row-file-server-")
            ready_marker = Path(startup_directory.name) / "listening"
            environment[_FILE_SERVER_READY_ENV] = str(ready_marker)
        process = factory(plan.command, env=environment, **streams)
        identity = (identity_factory or register_process)(process)
        if startup_directory is not None:
            _wait_for_file_server_ready(process, ready_marker, plan)
        if process.poll() is not None:
            raise ProcessLookupError("managed embedded server exited before its lifecycle state could be saved")
        record = MobaEmbeddedServerLifecycleRecord(
            service=plan.service,
            host=plan.host,
            port=plan.port,
            runtime_key=plan.runtime.key,
            command=plan.command,
            state="started",
            pid=int(process.pid),
            started_at=_now(),
            state_path=str(target_state_path),
            running=True,
            process_identity=identity,
            cron_generation=generation,
        )
        # Retain the verified PID for recovery even if a slow frozen worker
        # times out. The pending generation cannot dispatch a single job.
        write_json_atomic(target_state_path, record.to_dict(), private=True)
        if generation:
            wait_for_cron_ready(control, generation, process)
            if not change_cron_phase(control, generation, ("ready",), "active"):
                raise ValueError("the Cron startup generation changed")
    except BaseException:
        if generation:
            change_cron_phase(control, generation, ("pending", "ready", "active"), "revoked")
            if process is not None:
                try:
                    process.wait(timeout=CRON_STOP_TIMEOUT)
                except subprocess.TimeoutExpired as exc:
                    raise ValueError("Cron startup was cancelled; retry stop to confirm the process exited") from exc
        elif process is not None:
            terminate_owned_process(process)
        raise
    finally:
        if startup_directory is not None:
            startup_directory.cleanup()
    return record


class ServerOwnershipChanged(ValueError):
    """Another invocation replaced or stopped the server this caller started."""


def stop_moba_server(
    service: str,
    *,
    state_dir: Path | None = None,
    pid_probe: PidProbe | None = None,
    terminator: ProcessTerminator | None = None,
    lock_timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
    expected_record: MobaEmbeddedServerLifecycleRecord | None = None,
) -> MobaEmbeddedServerLifecycleRecord:
    service_key = _service_key(service)
    target_state_path = moba_server_state_path(service_key, state_dir=state_dir)
    with exclusive_file_lock(target_state_path, timeout_seconds=lock_timeout_seconds):
        return _stop_moba_server_locked(service_key, target_state_path, state_dir, pid_probe, terminator, expected_record)


def _stop_moba_server_locked(
    service_key: str,
    target_state_path: Path,
    state_dir: Path | None,
    pid_probe: PidProbe | None,
    terminator: ProcessTerminator | None,
    expected_record: MobaEmbeddedServerLifecycleRecord | None = None,
) -> MobaEmbeddedServerLifecycleRecord:
    record = load_moba_server_record(service_key, state_dir=state_dir, pid_probe=pid_probe)
    if expected_record is not None and (
        record is None or record.service != expected_record.service or record.state != "started"
        or record.pid != expected_record.pid or record.started_at != expected_record.started_at
        or record.cron_generation != expected_record.cron_generation
        or not expected_record.process_identity or record.process_identity != expected_record.process_identity
    ):
        raise ServerOwnershipChanged(f"the {service_key} instance is no longer owned by this caller")
    if record is None:
        raise ValueError(f"no managed embedded server state found at {target_state_path}")
    if record.cron_generation and record.pid is not None:
        # A one-file launcher owns the actual Python worker. Ending its
        # generation lets that worker exit and its launcher clean up normally.
        change_cron_phase(target_state_path.with_suffix(".control"), record.cron_generation,
                          ("pending", "ready", "active"), "revoked")
        if terminator is None:
            deadline = time.monotonic() + CRON_STOP_TIMEOUT
            while _server_process_running(record.pid, record.process_identity, record.cron_generation, target_state_path):
                if time.monotonic() >= deadline:
                    raise ValueError("Cron shutdown is pending; retry to confirm the original process exited")
                time.sleep(0.1)
    if terminator is not None:
        if record.pid is not None and record.running:
            terminator(record.pid)
    elif record.cron_generation and record.pid is not None:
        reap_exited_owned_process(record.pid, record.process_identity)
    elif record.pid is not None:
        terminate_recorded_process(record.pid, record.process_identity)
    elif record.state != "stopped":
        raise ValueError("managed embedded server state has no verifiable process; inspect the host process and recover its lifecycle state")
    stopped = MobaEmbeddedServerLifecycleRecord(
        service=record.service,
        host=record.host,
        port=record.port,
        runtime_key=record.runtime_key,
        command=record.command,
        state="stopped",
        pid=None,
        started_at=record.started_at,
        stopped_at=_now(),
        state_path=str(target_state_path),
        running=False,
        process_identity=record.process_identity,
    )
    write_json_atomic(target_state_path, stopped.to_dict(), private=True)
    return stopped


def _require_replaceable_server_record(service: str, state_dir: Path | None) -> None:
    record = load_moba_server_record(service, state_dir=state_dir)
    if record is None:
        return
    stored = json.loads(Path(record.state_path).read_text(encoding="utf-8"))
    if record.state not in {"started", "stopped"} or record.dry_run:
        raise ValueError("managed embedded server state is active or ambiguous; stop or recover it before starting again")
    if record.pid is None:
        if record.state == "stopped" and stored.get("running", False) is False:
            return
        raise ValueError("managed embedded server state is active or ambiguous; stop or recover it before starting again")
    # A stored "stopped" label can still carry a live process identity.
    if _server_process_running(record.pid, record.process_identity, record.cron_generation, Path(record.state_path)):
        raise ValueError("managed embedded server is already running; stop it before starting again")
    if record.cron_generation:
        reap_exited_owned_process(record.pid, record.process_identity)
    else:
        terminate_recorded_process(record.pid, record.process_identity)


def _server_process_running(pid: int, identity: dict[str, Any] | None, generation: str, state_path: Path) -> bool:
    try:
        return recorded_process_is_running(pid, identity)
    except ProcessIdentityError:
        # An independent macOS CLI has no Popen handle. The private generation
        # and kernel-held worker lease can confirm its scheduler without a PID signal.
        if (not generation or not uses_cron_worker_lease() or not identity or identity.get("kind") != "owned"
                or identity.get("pid") != pid or identity.get("version") != 1 or not identity.get("token")):
            raise
        return cron_worker_lease_held(state_path.with_suffix(".control"), generation)


def load_moba_server_record(
    service: str,
    *,
    state_dir: Path | None = None,
    pid_probe: PidProbe | None = None,
) -> MobaEmbeddedServerLifecycleRecord | None:
    service_key = _service_key(service)
    target_state_path = moba_server_state_path(service_key, state_dir=state_dir)
    if not target_state_path.exists():
        return None
    data = json.loads(target_state_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"embedded server state must be a JSON object: {target_state_path}")
    pid_value = data.get("pid")
    running = False
    if pid_value not in (None, "") and str(data.get("state", "")) == "started":
        pid = int(str(pid_value))
        generation = str(data.get("cron_generation") or "") if service_key == "cron" else ""
        running = pid_probe(pid) if pid_probe is not None else _server_process_running(
            pid, _record_process_identity(data), generation, target_state_path)
    return MobaEmbeddedServerLifecycleRecord.from_dict(data, state_path=target_state_path, running=running)


def moba_server_state_path(service: str, *, state_dir: Path | None = None) -> Path:
    service_key = _service_key(service)
    root = state_dir or (ensure_data_dir() / "servers")
    return root / f"{service_key}-server-state.json"


def validate_server_bind(host: str, *, allow_public_bind: bool = False) -> str:
    normalized = safe.host(host, "server bind host").lower()
    if _is_loopback_host(normalized):
        return host
    if not allow_public_bind:
        raise ValueError(
            "embedded servers refuse non-loopback bind hosts by default; "
            "use --allow-public-bind only for trusted networks"
        )
    return host


def run_http_server(host: str, port: int, root: Path, *, allow_public_bind: bool = False) -> None:
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from socket import SOCK_STREAM, getaddrinfo
    from socketserver import TCPServer

    bind_host = validate_server_bind(host, allow_public_bind=allow_public_bind)
    bind_port = safe.port(port, "server port")
    directory = _resolve_root("http", root)
    family, _, _, _, address = getaddrinfo(bind_host, bind_port, type=SOCK_STREAM)[0]

    class BoundHTTPServer(ThreadingHTTPServer):
        address_family = family

        def server_bind(self) -> None:
            # HTTPServer resolves the bound address with reverse DNS. The
            # static file handler only needs the local address and port.
            TCPServer.server_bind(self)
            bound_address = cast(tuple[str, int] | tuple[str, int, int, int], self.server_address)
            self.server_name, self.server_port = bound_address[:2]

    handler = partial(SimpleHTTPRequestHandler, directory=directory)
    with BoundHTTPServer(cast(tuple[str, int] | tuple[str, int, int, int], address), handler) as server:
        signal_file_server_ready()
        server.serve_forever()


def _service_status(
    service: str,
    *,
    system: str,
    which: WhichResolver,
    packaged_roots: Iterable[Path] | None,
    state_dir: Path | None,
    pid_probe: PidProbe | None,
) -> MobaEmbeddedServerServiceStatus:
    runtimes = discover_moba_server_runtimes(
        service,
        system=system,
        which=which,
        packaged_roots=packaged_roots,
    )
    lifecycle = load_moba_server_record(service, state_dir=state_dir, pid_probe=pid_probe)
    if service == "iperf":
        # Show the actual running protocol, including an explicit CLI v3 start.
        key = "iperf3" if lifecycle and lifecycle.running and lifecycle.runtime_key == "iperf3" else "iperf2"
        runtime = _select_runtime(tuple(item for item in runtimes if item.key == key))
    else:
        runtime = _select_runtime(runtimes)
    notes = list(runtime.notes)
    if not runtime.available:
        notes.append("Install or bundle a compatible daemon before starting this service.")
    startable = runtime.available and runtime.key not in {"ftpd", "telnetd", "nfsd"}
    if service == "vnc":
        password_file = os.environ.get("ROW_VNC_PASSWORD_FILE") or ""
        startable = startable and runtime.key == "x11vnc" and bool(password_file) and Path(password_file).is_file()
        if not startable:
            notes.append("Managed VNC requires x11vnc and an existing ROW_VNC_PASSWORD_FILE created with x11vnc -storepasswd.")
    return MobaEmbeddedServerServiceStatus(
        key=service,
        label=_service_label(service),
        default_port=SERVER_CONTROL_PORTS[service],
        available=runtime.available,
        startable=startable,
        selected_runtime=runtime.key,
        runtimes=runtimes,
        lifecycle=lifecycle,
        notes=notes,
    )


def _gui_config_row(
    service: MobaEmbeddedServerServiceStatus,
    *,
    hardening_profile: str,
    require_tls: bool,
    root: Path | str | None,
) -> MobaEmbeddedServerGuiConfigRow:
    runtime = next((item for item in service.runtimes if item.key == service.selected_runtime), service.runtimes[0])
    lifecycle_state = service.lifecycle.state if service.lifecycle is not None else "stopped"
    running = bool(service.lifecycle and service.lifecycle.running)
    status = "running" if running else ("available" if service.available else "missing")
    service_root = _command_root_arg(service.key, root)
    row_config = build_moba_server_config_plan(
        service.key,
        port=service.default_port,
        root=service_root or None,
        hardening_profile=hardening_profile,
        require_tls=require_tls and service.key != "cron",
    )
    return MobaEmbeddedServerGuiConfigRow(
        service=service.key,
        label=service.label,
        status=status,
        default_port=service.default_port,
        selected_runtime=service.selected_runtime,
        runtime_available=service.available,
        packaged_runtime=runtime.bundled,
        lifecycle_state=lifecycle_state,
        root_required=service.key in FILE_ROOT_SERVICES,
        hardening_profile=row_config.hardening_profile,
        auth_required=row_config.auth_required,
        tls_required=row_config.tls_required,
        config_action=_server_config_action(service.key, service.default_port, service_root, row_config.hardening_profile, require_tls),
        start_action=_server_start_action(service.key, service.default_port, service_root),
        stop_action=f"row servers stop {service.key}",
        notes=list(service.notes),
    )


def _packaged_daemon_paths(
    root: Path,
    system: str,
    service: str,
    runtime_key: str,
    executable: str,
) -> tuple[Path, ...]:
    names = [executable]
    if system == "windows" and not executable.lower().endswith(".exe"):
        names.append(f"{executable}.exe")
    return tuple(
        candidate
        for name in dict.fromkeys(names)
        for candidate in (
            root / service / name,
            root / service / "bin" / name,
            root / runtime_key / name,
            root / runtime_key / "bin" / name,
            root / "bin" / service / name,
            root / "bin" / name,
            root / system / service / name,
            root / system / service / "bin" / name,
        )
    )


def _runtime_definition_by_key(
    service: str,
    system: str,
    runtime_key: str | None,
) -> tuple[str, str, str, bool, bool, tuple[str, ...]]:
    definitions = _runtime_definitions(service, system)
    if runtime_key:
        requested = safe.option_value(runtime_key, "embedded server runtime").lower()
        for definition in definitions:
            if definition[0] == requested:
                return definition
        allowed = ", ".join(definition[0] for definition in definitions)
        raise ValueError(f"unsupported embedded server runtime for {service}: {requested}; expected one of: {allowed}")
    if len(definitions) == 1:
        return definitions[0]
    for definition in definitions:
        if definition[4] is False:
            return definition
    return definitions[0]


def _packaged_daemon_executable_name(system: str, executable: str) -> str:
    name = Path(executable).name
    if system == "windows" and not name.lower().endswith(".exe"):
        return f"{name}.exe"
    return name


def _safe_executable_name(value: str) -> str:
    name = safe.path_arg(value, "embedded server executable name")
    if "/" in name or "\\" in name or not name.strip():
        raise ValueError("embedded server executable name must be a filename, not a path")
    return name


def _merged_server_runtime_manifest(
    manifest_path: Path,
    *,
    release_target: str,
    system: str,
    service_record: dict[str, Any],
) -> dict[str, Any]:
    services: list[dict[str, Any]] = []
    helper_manifest: dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = {}
        if isinstance(existing, dict) and existing.get("schema") == SERVER_RUNTIME_BUNDLE_SCHEMA:
            raw_services = existing.get("services", [])
            if isinstance(raw_services, list):
                services = [item for item in raw_services if isinstance(item, dict)]
            if "openssh_helpers" in existing:
                helper_manifest["openssh_helpers"] = existing["openssh_helpers"]
    service_key = str(service_record.get("service") or "")
    services = [item for item in services if str(item.get("service") or "") != service_key]
    services.append(service_record)
    return {
        "schema": SERVER_RUNTIME_BUNDLE_SCHEMA,
        "release_target": release_target,
        "system": system,
        "services": sorted(services, key=lambda item: str(item.get("service") or "")),
        **helper_manifest,
    }


def _relative_to_root(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _packaged_runtime_manifest_path(executable: Path) -> Path:
    for parent in executable.resolve().parents:
        candidate = parent / SERVER_RUNTIME_MANIFEST_NAME
        if candidate.is_file():
            return candidate
    raise ValueError(f"packaged embedded server runtime has no integrity manifest: {executable}")


def _manifest_runtime_record(
    manifest_path: Path, runtime: MobaEmbeddedServerRuntime,
) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"packaged embedded server manifest is unreadable: {manifest_path}") from exc
    if not isinstance(manifest, dict) or not isinstance(services := manifest.get("services"), list):
        raise ValueError(f"packaged embedded server manifest is malformed: {manifest_path}")
    for item in services:
        if not isinstance(item, dict) or str(item.get("service") or "") != runtime.service:
            continue
        record = item.get("runtime")
        if isinstance(record, dict) and str(record.get("key") or "") == runtime.key:
            return manifest, record
    raise ValueError(f"packaged embedded server runtime is not recorded in {manifest_path.name}: {runtime.key}")


def verify_packaged_openssh_helpers(root: Path, hashes: Any) -> dict[str, str]:
    """Verify the two companion executables in the package-owned libexec directory."""
    if not isinstance(hashes, dict) or hashes.keys() != set(SERVER_OPENSSH_HELPERS):
        raise ValueError("OpenSSH helper manifest must record sshd-session and sshd-auth")
    root = root.resolve()
    verified = {}
    for name in SERVER_OPENSSH_HELPERS:
        relative = f"{SERVER_OPENSSH_HELPER_DIR}/{name}"
        helper = root / relative
        expected = hashes[name]
        if not isinstance(expected, str) or re.fullmatch(r"[0-9a-f]{64}", expected) is None:
            raise ValueError(f"OpenSSH helper has an invalid SHA-256: {name}")
        if helper.resolve() != helper or not helper.is_file() or not 0 < helper.stat().st_size <= SERVER_RUNTIME_MAX_BYTES:
            raise ValueError(f"OpenSSH helper must be a regular package file: {helper}")
        if not hmac.compare_digest(_sha256_file(helper), expected):
            raise ValueError(f"OpenSSH helper failed its integrity check: {helper}")
        verified[relative] = expected
    return verified


def verify_packaged_runtime_integrity(runtime: MobaEmbeddedServerRuntime) -> None:
    """Refuse to launch a packaged daemon whose bytes no longer match its manifest."""
    if not runtime.bundled:
        return
    executable = Path(runtime.executable)
    manifest_path = _packaged_runtime_manifest_path(executable)
    manifest, record = _manifest_runtime_record(manifest_path, runtime)
    recorded_executable = manifest_path.parent / str(record.get("executable") or "")
    if recorded_executable.resolve() != executable.resolve():
        raise ValueError(
            f"packaged embedded server runtime path does not match its manifest record: {executable}"
        )
    expected = str(record.get("sha256") or "")
    if not expected:
        raise ValueError(f"packaged embedded server runtime has no recorded sha256: {runtime.key}")
    if not hmac.compare_digest(_sha256_file(executable), expected):
        raise ValueError(f"packaged embedded server runtime failed its integrity check: {executable}")
    if runtime.service in {"ssh", "sftp"} and "openssh_helpers" in manifest:
        verify_packaged_openssh_helpers(manifest_path.parent, manifest["openssh_helpers"])


def _chmod_executable(path: Path) -> None:
    try:
        path.chmod(path.stat().st_mode | 0o111)
    except OSError:
        pass


def _runtime_definitions(
    service: str,
    system: str,
) -> tuple[tuple[str, str, str, bool, bool, tuple[str, ...]], ...]:
    external = ("Host-provided daemon adapter; not yet a bundled ROW runtime.",)
    if service == "cron":
        return (("row-cron", "Current-user crontab scheduler", "python", False, True,
                 ("Five-field user crontab; jobs run under the current account.",)),)
    if service == "iperf":
        return (("iperf2", "Iperf 2 throughput server", "iperf", False, False, external),
                ("iperf3", "Iperf 3 throughput server", "iperf3", False, False, external))
    if service == "http":
        return (
            (
                "python-http",
                "Python HTTP static server",
                "python",
                False,
                True,
                ("Built-in Python http.server adapter with loopback-safe defaults.",),
            ),
        )
    if service == "ftp":
        return (
            ("pyftpdlib", "pyftpdlib FTP server", "pyftpdlib", False, False, ("Authenticated FTP requires pyftpdlib in the ROW Python runtime.",)),
            ("ftpd", "System FTP daemon", "ftpd", False, False, external),
        )
    if service == "tftp":
        executable = "tftpd.exe" if system == "windows" else "in.tftpd"
        return (
            ("tftpd", "TFTP daemon", executable, False, False, external),
            ("atftpd", "Advanced TFTP daemon", "atftpd", False, False, external),
        )
    if service == "ssh":
        return (("sshd", "OpenSSH server daemon", "sshd", False, False, external),)
    if service == "sftp":
        return (("sshd-sftp", "OpenSSH SFTP subsystem via sshd", "sshd", False, False, external),)
    if service == "telnet":
        executable = "tlntsvr.exe" if system == "windows" else "telnetd"
        return (("telnetd", "Telnet daemon", executable, False, False, external),)
    if service == "vnc":
        return (
            ("x11vnc", "x11vnc server", "x11vnc", False, False, external),
            ("vncserver", "VNC server", "vncserver", False, False, external),
        )
    if service == "nfs":
        executable = "nfsd.exe" if system == "windows" else "nfsd"
        return (("nfsd", "NFS daemon", executable, False, False, external),)
    raise ValueError(f"unsupported embedded server service: {service}")


def _runtime_command(
    runtime: MobaEmbeddedServerRuntime,
    host: str,
    port: int,
    root: Path | None,
) -> list[str]:
    executable = safe.path_arg(runtime.executable, "embedded server executable")
    if runtime.key in {"iperf2", "iperf3"}:
        ipv6 = ["-V"] if runtime.key == "iperf2" and ":" in host else []
        return [executable, "-s", *ipv6, "-B", host, "-p", str(port)]
    if runtime.key == "python-http":
        if root is None:
            raise ValueError("http server requires a root directory")
        if getattr(sys, "frozen", False):
            command = _frozen_server_command("http", "HTTP")
        else:
            command = [executable, "-m", "remote_ops_workspace", "servers", "_http-runtime"]
        command.extend(("--host", host, "--port", str(port), "--root", str(root)))
        if not _is_loopback_host(host.lower()):
            command.append("--allow-public-bind")
        return command
    if runtime.key == "pyftpdlib":
        if root is None:
            raise ValueError("ftp server requires a root directory")
        # The upstream CLI defaults to anonymous access and accepts passwords
        # in argv. Our runner requires credentials from the child environment.
        return [*_ftp_runner_command(), "--host", host, "--port", str(port), "--root", str(root)]
    if runtime.key == "ftpd":
        if root is None:
            raise ValueError("ftp server requires a root directory")
        return [executable, "-D", "-P", str(port), "-a", host, str(root)]
    if runtime.key in {"tftpd", "atftpd"}:
        if root is None:
            raise ValueError("tftp server requires a root directory")
        if runtime.key == "atftpd":
            return [executable, "--daemon", "--no-fork", "--bind-address", host, "--port", str(port), str(root)]
        address = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        return [executable, "--foreground", "--address", address, str(root)]
    if runtime.key == "sshd":
        return [executable, "-D", "-p", str(port), "-o", f"ListenAddress={host}", "-o", "PermitEmptyPasswords=no", "-o", "PermitRootLogin=no"]
    if runtime.key == "sshd-sftp":
        return [executable, "-D", "-p", str(port), "-o", f"ListenAddress={host}", "-o", "Subsystem=sftp internal-sftp", "-o", "PermitEmptyPasswords=no", "-o", "PermitRootLogin=no"]
    if runtime.key == "telnetd":
        return []
    if runtime.key == "x11vnc":
        password_file = os.environ.get("ROW_VNC_PASSWORD_FILE") or "<ROW_VNC_PASSWORD_FILE>"
        return [executable, "-listen", host, "-rfbport", str(port), "-forever", "-rfbauth", password_file]
    if runtime.key == "vncserver":
        return [executable, "-rfbport", str(port), "-localhost", "yes" if _is_loopback_host(host.lower()) else "no"]
    if runtime.key == "nfsd":
        return []
    raise ValueError(f"unsupported embedded server runtime: {runtime.key}")


def _ftp_runner_command() -> list[str]:
    if not getattr(sys, "frozen", False):
        return [sys.executable, "-m", "remote_ops_workspace.embedded_ftp"]
    return _frozen_server_command("ftp", "authenticated FTP")


def _frozen_server_command(service: str, label: str) -> list[str]:
    executable = Path(sys.executable)
    arguments = ["servers", f"_{service}-runtime"]
    # The macOS app launcher already delegates all supplied arguments to the
    # CLI, whereas Windows has separate GUI and console entry points.
    if platform.system().lower() == "darwin" and executable.is_file():
        return [str(executable), *arguments]
    name = "row.exe" if os.name == "nt" else "row"
    candidates = (executable.with_name(name), executable.parent / "bin" / name)
    for candidate in candidates:
        if candidate.is_file():
            return [str(candidate), *arguments]
    raise ValueError(f"native {label} requires the packaged row CLI helper alongside the GUI")


def _host_managed_config(service: str, host: str, port: int) -> dict[str, Any]:
    """Concrete administrator settings, separate from managed process claims."""
    if service == "telnet":
        legacy_daemon = "/usr/sbin/in.telnetd"
        daemon = legacy_daemon if Path(legacy_daemon).is_file() else "/usr/sbin/telnetd"
        return {
            "implementation": "xinetd", "service": {
                "type": "UNLISTED", "socket_type": "stream", "protocol": "tcp",
                "wait": "no", "user": "root", "server": daemon,
                "bind": host, "port": port,
                "only_from": "127.0.0.0/8 ::1" if _is_loopback_host(host.lower()) else "ADMINISTRATOR_CLIENT_ALLOWLIST_REQUIRED",
                "disable": "yes",
            },
            "requirements": ["administrator-approved patched telnetd", "system PAM/login authentication", "explicit insecure-protocol approval", "verify effective listener and client allowlist before enabling"],
        }
    # Older rpc.nfsd builds interpret every nonempty rdma value as a legacy
    # port name when it does not enable RDMA as a boolean.
    return {
        "implementation": "Linux nfs-utils", "nfs.conf": {
            "nfsd": {"host": host, "port": port, "vers3": "n", "vers4": "y", "udp": "n", "tcp": "y"},
        },
        "requirements": [
            "administrator-approved exports with explicit client and sec=krb5p policy",
            "stop existing nfsd before applying listener changes",
            "remove rdma and rdma-port settings and --rdma flags from the effective NFS configuration",
            "verify mountd/rpcbind/lockd auxiliary listeners and firewall",
            "verify effective server configuration after restart",
        ],
    }


def _hardening_profile(value: str) -> str:
    profile = safe.option_value(value, "embedded server hardening profile").lower()
    if profile not in {"loopback-private", "strict-private", "trusted-lan"}:
        raise ValueError("embedded server hardening profile must be one of: loopback-private, strict-private, trusted-lan")
    return profile


def _required_mapping(
    data: dict[str, Any],
    key: str,
    errors: list[str],
    *,
    prefix: str = "",
) -> dict[str, Any]:
    raw = data.get(key)
    label = f"{prefix}{key}"
    if not isinstance(raw, dict):
        errors.append(f"{label} must be an object")
        return {}
    return raw


def _required_text(
    data: dict[str, Any],
    key: str,
    errors: list[str],
    *,
    prefix: str = "",
) -> str:
    value = str(data.get(key) or "")
    label = f"{prefix}{key}"
    if not value:
        errors.append(f"{label} is required")
        return ""
    try:
        return safe.clean_text(value, label)
    except ValueError as exc:
        errors.append(f"{label} is invalid: {exc}")
        return value


def _validate_asset_hash(
    relative_or_absolute: str,
    expected_sha256: str,
    assets_dir: Path,
    errors: list[str],
    label: str,
) -> Path | None:
    if not relative_or_absolute or not expected_sha256:
        return None
    if not _is_hex_sha256(expected_sha256):
        errors.append(f"{label} sha256 must be a lowercase 64-character SHA-256 digest")
        return None
    asset_path = _resolve_evidence_asset(relative_or_absolute, assets_dir, errors, label)
    if asset_path is None:
        return None
    if not asset_path.is_file():
        errors.append(f"{label} file is missing: {asset_path}")
        return None
    actual = _sha256_file(asset_path)
    if actual != expected_sha256:
        errors.append(f"{label} SHA-256 mismatch: expected {expected_sha256}, got {actual}")
        return None
    return asset_path


def _resolve_evidence_asset(
    relative_or_absolute: str,
    assets_dir: Path,
    errors: list[str],
    label: str,
) -> Path | None:
    root = assets_dir.resolve()
    raw = Path(relative_or_absolute)
    candidate = raw if raw.is_absolute() else root / raw
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        errors.append(f"{label} must stay inside assets_dir: {relative_or_absolute}")
        return None
    return resolved


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_hex_sha256(value: str) -> bool:
    return re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _plan_notes(
    service: str,
    runtime: MobaEmbeddedServerRuntime,
    host: str,
    root: Path | None,
) -> list[str]:
    if service == "cron":
        return list(runtime.notes)
    notes = [
        f"MobaXterm-style embedded {service} server workflow.",
        "Server binds to loopback by default; public binds require --allow-public-bind.",
        *runtime.notes,
    ]
    if root is not None:
        notes.append(f"Serving root: {root}")
    if not runtime.available:
        notes.append(f"Selected runtime is not available on PATH: {runtime.label}.")
    if not _is_loopback_host(host.lower()):
        notes.append("Public bind requested; use only on a trusted network.")
    return notes


def _select_runtime(runtimes: tuple[MobaEmbeddedServerRuntime, ...]) -> MobaEmbeddedServerRuntime:
    for runtime in runtimes:
        if runtime.available:
            return runtime
    if not runtimes:
        raise ValueError("no embedded server runtimes are defined")
    return runtimes[0]


def _command_root_arg(service: str, root: Path | str | None) -> str:
    if service not in FILE_ROOT_SERVICES:
        return ""
    return str(Path(root).resolve() if root is not None else Path.cwd().resolve())


def _server_config_action(
    service: str,
    port: int,
    root: str,
    hardening_profile: str,
    require_tls: bool,
) -> str:
    if service == "cron":
        return "row servers config-plan cron"
    command = [
        "row",
        "servers",
        "config-plan",
        service,
        "--port",
        str(port),
        "--hardening-profile",
        hardening_profile,
    ]
    if root:
        command.extend(["--root", root])
    if require_tls:
        command.append("--require-tls")
    return " ".join(command)


def _server_start_action(service: str, port: int, root: str) -> str:
    if service == "cron":
        return "row servers start cron"
    command = ["row", "servers", "start", service, "--port", str(port)]
    if root:
        command.extend(["--root", root])
    return " ".join(command)


def _resolve_root(service: str, root: Path | str | None) -> Path | None:
    if service not in FILE_ROOT_SERVICES:
        return None
    candidate = Path(root) if root is not None else Path.cwd()
    resolved = candidate.resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise ValueError(f"{service} server root does not exist or is not a directory: {resolved}")
    return resolved


def _service_key(value: str) -> str:
    key = safe.option_value(value, "embedded server service").lower()
    if key not in SERVER_CONTROL_PORTS:
        allowed = ", ".join(SERVER_CONTROL_PORTS)
        raise ValueError(f"unsupported embedded server service: {key}; expected one of: {allowed}")
    return key


def _service_label(service: str) -> str:
    return {
        "cron": "Cron server",
        "iperf": "Iperf server",
        "http": "HTTP static file server",
        "ftp": "FTP file server",
        "tftp": "TFTP file server",
        "ssh": "SSH server",
        "sftp": "SFTP server",
        "telnet": "Telnet server",
        "vnc": "VNC server",
        "nfs": "NFS server",
    }[service]


def _is_loopback_host(host: str) -> bool:
    if host in {"localhost", "ip6-localhost"}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    return process_is_running(pid)


def _record_process_identity(data: dict[str, Any]) -> dict[str, Any] | None:
    identity = data.get("process_identity")
    if identity is not None and not isinstance(identity, dict):
        raise ValueError("managed embedded server process_identity must be a JSON object")
    return identity


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
