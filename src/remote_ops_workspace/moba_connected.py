from __future__ import annotations

import re
import shlex
from collections.abc import Mapping
from dataclasses import dataclass, field
from dataclasses import replace as replace_dataclass
from pathlib import PurePosixPath
from urllib.parse import unquote

from . import command_safety as safe
from .file_transfer import SftpBatchPlan, build_sftp_interactive_plan, build_sftp_list_plan
from .launcher import LaunchPlan, build_launch_plan
from .moba_text import MobaTextEditorTabPlan, build_moba_text_editor_tab_plan
from .models import Profile
from .terminal import ssh_connection_key

REMOTE_MONITORING_SCRIPT = (
    "LC_ALL=C; export LC_ALL; "
    # Keep a slow filesystem probe from consuming the entire SSH refresh.
    "monitor_df() { "
    "if command -v timeout >/dev/null 2>&1; then timeout -k 1 1 df \"$@\"; "
    "else df \"$@\"; fi; "
    "}; "
    "cpu_sample() { "
    "awk '$1==\"cpu\" && NF>=5{printf \"%.0f/%.0f\", $2+$3+$4+$5+$6+$7+$8+$9, $5+$6; exit}' "
    "/proc/stat 2>/dev/null; "
    "}; "
    "cpu_before=$(cpu_sample) || cpu_before=; "
    "net_sample() { "
    "awk 'NR==1{time=$1; next} "
    "FNR>2 && $1 !~ /^lo:/ {rx+=$2; tx+=$10; seen=1} "
    "END{if (seen && time ~ /^[0-9]+[.][0-9]+$/) printf \"%.0f/%.0f/%s\", tx, rx, time}' "
    "/proc/uptime /proc/net/dev 2>/dev/null; "
    "}; "
    "net_before=$(net_sample) || net_before=; "
    "sleep 0.2; "
    "cpu_after=$(cpu_sample) || cpu_after=; "
    "net_after=$(net_sample) || net_after=; "
    "cpu=$(awk -v before=\"$cpu_before\" -v after=\"$cpu_after\" 'BEGIN{"
    "if(split(before,b,\"/\")!=2 || split(after,a,\"/\")!=2) exit; "
    "total=a[1]-b[1]; idle=a[2]-b[2]; "
    "if(total>0 && idle>=0 && idle<=total) printf \"%d\", ((total-idle)*100)/total}'); "
    '[ -n "$cpu" ] || cpu=-; '
    "mem=$(awk '/^MemTotal:/{t=$2}/^MemAvailable:/{a=$2; available=1}"
    "/^MemFree:/{f=$2; free=1}/^Buffers:/{b=$2; buffers=1}/^Cached:/{c=$2; cached=1}"
    "END{if(!available && free && buffers && cached){a=f+b+c; available=1} "
    "if(available && t>0 && a>=0 && a<=t) print int((t-a)/1024)\"/\"int(t/1024)}' "
    "/proc/meminfo 2>/dev/null) || mem=; "
    '[ -n "$mem" ] || mem=-; '
    "disk=$(monitor_df -Pk / 2>/dev/null | awk 'NR>1 && $NF ~ /^\\//{print int($(NF-3)/1024)\"/\"int($(NF-4)/1024); exit}'); "
    "[ -n \"$disk\" ] || disk=-; "
    "load=$(awk 'NR==1 && $1 ~ /^[0-9]+[.][0-9]+$/{print $1}' /proc/loadavg 2>/dev/null) || load=; "
    '[ -n "$load" ] || load=-; '
    "users=$( (who 2>/dev/null && printf '\\nROW_WHO_SAMPLE_DONE\\n') | "
    "awk '$0==\"ROW_WHO_SAMPLE_DONE\"{done=1;next} NF{count++} END{if(done) print count+0}'); "
    '[ -n "$users" ] || users=-; '
    "connections=$( "
    "set --; "
    "for table in /proc/net/tcp /proc/net/tcp6; do "
    'if [ -r "$table" ]; then set -- "$@" "$table"; fi; '
    "done; "
    'if [ "$#" -gt 0 ]; then '
    "awk 'FNR>1 && $1 ~ /^[0-9]+:$/ {count++} END{print count+0}' \"$@\" 2>/dev/null; "
    "else "
    "(ss -Htan 2>/dev/null && printf '\\nROW_TCP_SAMPLE_DONE\\n') | "
    "awk '$0==\"ROW_TCP_SAMPLE_DONE\"{done=1;next} NF{count++} END{if(done) print count+0}'; "
    "fi) || connections=; "
    '[ -n "$connections" ] || connections=-; '
    "processes=$( (ps -e 2>/dev/null && printf '\\nROW_PS_SAMPLE_DONE\\n') | "
    "awk '$0==\"ROW_PS_SAMPLE_DONE\"{done=1;next} NR>1 && NF{count++} END{if(done) print count+0}'); "
    '[ -n "$processes" ] || processes=-; '
    "uptime_seconds=$(awk 'NR==1 && $1 ~ /^[0-9]+[.][0-9]+$/{print int($1)}' /proc/uptime 2>/dev/null) "
    "|| uptime_seconds=; "
    '[ -n "$uptime_seconds" ] || uptime_seconds=-; '
    "sessions=$users; "
    # The telemetry bar can display up to eight mount readings.
    "mounts=$(monitor_df -Pk 2>/dev/null | awk 'NR>1 && $NF ~ /^\\//"
    "{printf \"%s%s:%s\", seen ? \"|\" : \"\", $NF, $(NF-1); if (++seen == 8) exit}'); "
    "[ -n \"$mounts\" ] || mounts=-; "
    "net_up_mbps=; net_down_mbps=; "
    'if [ -n "$net_before" ] && [ -n "$net_after" ]; then '
    "net_rates=$(awk -F/ -v before=\"$net_before\" -v after=\"$net_after\" "
    "'BEGIN {split(before,b,\"/\"); split(after,a,\"/\"); seconds=a[3]-b[3]; "
    "up=a[1]-b[1]; down=a[2]-b[2]; if (up<0) up=0; if (down<0) down=0; "
    "if (seconds>0) printf \"%.2f/%.2f\", up*8/(seconds*1000000), down*8/(seconds*1000000)}'); "
    "net_up_mbps=${net_rates%/*}; net_down_mbps=${net_rates#*/}; "
    "fi; "
    '[ -n "$net_up_mbps" ] || net_up_mbps=-; '
    '[ -n "$net_down_mbps" ] || net_down_mbps=-; '
    "printf 'cpu=%s mem_mb=%s disk_mb=%s load=%s users=%s connections=%s processes=%s "
    "net_up_mbps=%s net_down_mbps=%s uptime_seconds=%s sessions=%s mounts=%s\\n' "
    "\"$cpu\" \"$mem\" \"$disk\" \"$load\" \"$users\" \"$connections\" \"$processes\" "
    "\"$net_up_mbps\" \"$net_down_mbps\" \"$uptime_seconds\" \"$sessions\" \"$mounts\""
)

MOBA_TELEMETRY_ICON_SIZE = 12
MOBA_TELEMETRY_ICON_ACCENTS = {
    "host": "#35d7c7",
    "cpu": "#f4c430",
    "memory": "#6ac76a",
    "disk": "#6ac76a",
    "upload": "#4da3ff",
    "download": "#4da3ff",
    "connection": "#35d7c7",
    "process": "#f4c430",
}
MOBA_TELEMETRY_BASE_CELL_WIDTHS = {
    "target": 165,
    "cpu": 60,
    "memory": 125,
    "disk": 124,
    "net-up": 88,
    "net-down": 88,
    "connections": 145,
    "processes": 77,
}
MOBA_TELEMETRY_OPTIONAL_CELL_WIDTHS = {
    "uptime": 82,
    "sessions": 112,
    "filesystems": 164,
}
MOBA_TELEMETRY_CELL_WIDTHS = {
    **MOBA_TELEMETRY_BASE_CELL_WIDTHS,
    **MOBA_TELEMETRY_OPTIONAL_CELL_WIDTHS,
}
MOBA_TELEMETRY_BAR_HEIGHT = 24
MOBA_TELEMETRY_START_X = 10
MOBA_TELEMETRY_CELL_Y = 1
MOBA_TELEMETRY_CELL_HEIGHT = 22
MOBA_TELEMETRY_SEPARATOR_TOP = 2
MOBA_TELEMETRY_SEPARATOR_BOTTOM = 22
MOBA_TELEMETRY_ICON_X = 5
MOBA_TELEMETRY_ICON_Y = 5
MOBA_TELEMETRY_LABEL_X = 22
MOBA_TELEMETRY_LABEL_Y = 6
MOBA_TELEMETRY_LABEL_FONT_SIZE = 9
MOBA_SMARTCARD_PROVIDER_ALIASES = {
    "capi": "Microsoft CryptoAPI/CAPI",
    "cryptoapi": "Microsoft CryptoAPI/CAPI",
    "microsoft-capi": "Microsoft CryptoAPI/CAPI",
    "microsoft-cryptoapi": "Microsoft CryptoAPI/CAPI",
    "windows-capi": "Microsoft CryptoAPI/CAPI",
    "windows-cryptoapi": "Microsoft CryptoAPI/CAPI",
}
MOBA_SMARTCARD_BOOLEAN_KEYS = {
    "smartcard_auth",
    "smart_card_auth",
    "mobagent_smartcard",
    "add_smartcard_to_mobagent",
}
MOBA_SMARTCARD_MARKER_KEYS = {
    "smartcard_provider",
    "smart_card_provider",
    "pkcs11_provider",
    "smartcard_pkcs11_provider",
    "smart_card_pkcs11_provider",
    "certificate_file",
    "ssh_certificate_file",
    "smartcard_certificate_file",
    "smart_card_certificate_file",
    "smartcard_cert_file",
    "identity_agent",
    "ssh_identity_agent",
    "mobagent_socket",
    "security_key_provider",
    "ssh_security_key_provider",
    "sk_provider",
}
MOBA_CONNECTED_SSH_BROWSER_LOCATIONS = {"side-by-side", "below-terminal", "hidden"}
MOBA_CONNECTED_SSH_BROWSER_DEFAULT_LOCATION = "side-by-side"
MOBA_CONNECTED_SSH_BROWSER_DEFAULT_COLUMNS = {
    "name": 182,
    "size": 78,
    "modified": 94,
}
MOBA_CONNECTED_SSH_BROWSER_MIN_COLUMN_WIDTH = 48
MOBA_CONNECTED_SSH_BROWSER_MAX_COLUMN_WIDTH = 640


@dataclass(frozen=True, slots=True)
class RemoteFileEntry:
    name: str
    kind: str
    size_kb: int
    modified: str

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "kind": self.kind,
            "size_kb": self.size_kb,
            "modified": self.modified,
        }


@dataclass(frozen=True, slots=True)
class SshConnectionCapability:
    key: str
    label: str
    value: str
    status: str
    note: str = ""

    def line(self, *, label_width: int = 15) -> str:
        return f"{self.label:<{label_width}}: {self.value}"

    def to_dict(self) -> dict[str, str]:
        return {
            "key": self.key,
            "label": self.label,
            "value": self.value,
            "status": self.status,
            "note": self.note,
            "line": self.line(),
        }


@dataclass(frozen=True, slots=True)
class SshConnectionBanner:
    title: str
    direct_ssh: bool
    ssh_compression: bool
    smartcard_auth: bool
    ssh_browser: bool
    x11_forwarding: str
    smartcard_provider: str = ""

    def target_line(self) -> str:
        return f"SSH session to {self.title}"

    def capability_rows(self) -> tuple[SshConnectionCapability, ...]:
        x11_disabled = self.x11_forwarding.startswith("disabled")
        return (
            SshConnectionCapability("direct-ssh", "Direct SSH", checkmark(self.direct_ssh), bool_status(self.direct_ssh)),
            SshConnectionCapability(
                "ssh-compression",
                "SSH compression",
                checkmark(self.ssh_compression),
                bool_status(self.ssh_compression),
            ),
            SshConnectionCapability(
                "smartcard-auth",
                "Smart card auth",
                checkmark(self.smartcard_auth),
                bool_status(self.smartcard_auth),
                self.smartcard_provider,
            ),
            SshConnectionCapability(
                "ssh-browser",
                "SSH-browser",
                checkmark(self.ssh_browser),
                bool_status(self.ssh_browser),
            ),
            SshConnectionCapability(
                "x11-forwarding",
                "X11-forwarding",
                self.x11_forwarding,
                "disabled" if x11_disabled else "ok",
                "server-disabled" if x11_disabled else "",
            ),
        )

    def footer_links(self) -> tuple[str, str]:
        return ("help", "website")

    def lines(self) -> list[str]:
        return [
            self.target_line(),
            *(row.line() for row in self.capability_rows()),
        ]

    def to_dict(self) -> dict[str, object]:
        return {
            "title": self.title,
            "direct_ssh": self.direct_ssh,
            "ssh_compression": self.ssh_compression,
            "smartcard_auth": self.smartcard_auth,
            "smartcard_provider": self.smartcard_provider,
            "ssh_browser": self.ssh_browser,
            "x11_forwarding": self.x11_forwarding,
            "lines": self.lines(),
            "capabilities": [row.to_dict() for row in self.capability_rows()],
            "footer_links": list(self.footer_links()),
        }


@dataclass(frozen=True, slots=True)
class RemoteMonitoringPlan:
    profile_name: str
    command: list[str]
    notes: list[str] = field(default_factory=list)

    def printable(self) -> str:
        return shlex.join(self.command)

    def to_dict(self) -> dict[str, object]:
        return {
            "profile_name": self.profile_name,
            "command": self.command,
            "notes": self.notes,
        }


@dataclass(frozen=True, slots=True)
class RemoteMonitoringSnapshot:
    cpu_percent: int | None
    memory_used_gb: float | None
    memory_total_gb: float | None
    disk_used_gb: float | None
    disk_total_gb: float | None
    net_up_mbps: float | None
    net_down_mbps: float | None
    connection_count: int | None
    process_count: int | None
    load_average: str | None = "0.00"
    observed: bool = True
    uptime_seconds: int | None = None
    session_count: int | None = None
    filesystem_usage: tuple[tuple[str, int], ...] = ()

    @property
    def memory_label(self) -> str:
        if self.memory_used_gb is None or self.memory_total_gb is None:
            return "Unavailable"
        return (
            f"{_format_monitoring_gb(self.memory_used_gb)} GB / "
            f"{_format_monitoring_gb(self.memory_total_gb)} GB"
        )

    @property
    def disk_label(self) -> str:
        if self.disk_used_gb is None or self.disk_total_gb is None:
            return "Unavailable"
        return (
            f"{_format_monitoring_gb(self.disk_used_gb)} GB / "
            f"{_format_monitoring_gb(self.disk_total_gb)} GB"
        )

    @property
    def network_label(self) -> str:
        if self.net_up_mbps is None or self.net_down_mbps is None:
            return "Unavailable"
        return f"{self.net_up_mbps:.2f} Mb/s up, {self.net_down_mbps:.2f} Mb/s down"

    @property
    def uptime_label(self) -> str:
        if self.uptime_seconds is None:
            return "Unavailable"
        seconds = max(0, int(self.uptime_seconds))
        days, remainder = divmod(seconds, 86_400)
        hours, remainder = divmod(remainder, 3_600)
        minutes = remainder // 60
        if days:
            return f"{days}d {hours}h"
        if hours:
            return f"{hours} hour" if hours == 1 else f"{hours} hours"
        return f"{minutes} min"

    @property
    def filesystem_label(self) -> str:
        if not self.filesystem_usage:
            return "Unavailable"
        return " ".join(f"{mount}: {usage}%" for mount, usage in self.filesystem_usage)

    def to_dict(self) -> dict[str, object]:
        return {
            "cpu_percent": self.cpu_percent,
            "memory_used_gb": self.memory_used_gb,
            "memory_total_gb": self.memory_total_gb,
            "disk_used_gb": self.disk_used_gb,
            "disk_total_gb": self.disk_total_gb,
            "net_up_mbps": self.net_up_mbps,
            "net_down_mbps": self.net_down_mbps,
            "connection_count": self.connection_count,
            "process_count": self.process_count,
            "load_average": self.load_average,
            "observed": self.observed,
            "uptime_seconds": self.uptime_seconds,
            "session_count": self.session_count,
            "filesystem_usage": [
                {"mount": mount, "usage_percent": usage}
                for mount, usage in self.filesystem_usage
            ],
        }


@dataclass(frozen=True, slots=True)
class MobaTelemetrySegment:
    key: str
    icon_key: str
    label: str
    value: str

    def to_dict(self) -> dict[str, str]:
        return {
            "key": self.key,
            "icon_key": self.icon_key,
            "label": self.label,
            "value": self.value,
        }


@dataclass(frozen=True, slots=True)
class MobaTelemetryCell:
    key: str
    icon_key: str
    icon_accent: str
    icon_size: int
    label: str
    value: str
    display_text: str
    width: int

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "icon_key": self.icon_key,
            "icon_accent": self.icon_accent,
            "icon_size": self.icon_size,
            "label": self.label,
            "value": self.value,
            "display_text": self.display_text,
            "width": self.width,
        }


@dataclass(frozen=True, slots=True)
class MobaTelemetryCellGeometry:
    key: str
    static_x: int
    static_y: int
    width: int
    height: int
    icon_x: int
    icon_y: int
    icon_size: int
    label_x: int
    label_y: int
    label_font_size: int
    separator_top: int
    separator_bottom: int

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "static_x": self.static_x,
            "static_y": self.static_y,
            "width": self.width,
            "height": self.height,
            "icon_x": self.icon_x,
            "icon_y": self.icon_y,
            "icon_size": self.icon_size,
            "label_x": self.label_x,
            "label_y": self.label_y,
            "label_font_size": self.label_font_size,
            "separator_top": self.separator_top,
            "separator_bottom": self.separator_bottom,
        }


@dataclass(frozen=True, slots=True)
class MobaConnectedTabChromeItem:
    key: str
    label: str
    icon_key: str
    active: bool
    closeable: bool
    width: int
    tooltip: str

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "label": self.label,
            "icon_key": self.icon_key,
            "active": self.active,
            "closeable": self.closeable,
            "width": self.width,
            "tooltip": self.tooltip,
        }


@dataclass(frozen=True, slots=True)
class MobaConnectedTabChromeGeometry:
    key: str
    width: int
    height: int
    corner_radius: int
    icon_x: int
    icon_y: int
    icon_size: int
    label_x: int
    label_y: int
    close_right_offset: int
    close_y: int
    plus_x: int
    plus_y: int
    gap_after: int

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "width": self.width,
            "height": self.height,
            "corner_radius": self.corner_radius,
            "icon_x": self.icon_x,
            "icon_y": self.icon_y,
            "icon_size": self.icon_size,
            "label_x": self.label_x,
            "label_y": self.label_y,
            "close_right_offset": self.close_right_offset,
            "close_y": self.close_y,
            "plus_x": self.plus_x,
            "plus_y": self.plus_y,
            "gap_after": self.gap_after,
        }


@dataclass(frozen=True, slots=True)
class MobaTerminalTranscriptLine:
    key: str
    text: str
    tone: str

    def to_dict(self) -> dict[str, str]:
        return {
            "key": self.key,
            "text": self.text,
            "tone": self.tone,
        }


@dataclass(frozen=True, slots=True)
class MobaConnectedSshBrowserState:
    location: str
    column_widths: dict[str, int]
    overwrite_confirmation: bool
    terminal_visible: bool
    browser_visible: bool
    render_source: str

    def to_dict(self) -> dict[str, object]:
        return {
            "location": self.location,
            "column_widths": dict(self.column_widths),
            "overwrite_confirmation": self.overwrite_confirmation,
            "terminal_visible": self.terminal_visible,
            "browser_visible": self.browser_visible,
            "render_source": self.render_source,
        }


@dataclass(frozen=True, slots=True)
class MobaSmartCardSelectionState:
    enabled: bool
    provider_label: str
    provider_key: str
    certificate_id: str
    certificate_label: str
    public_key: str
    add_to_mobagent: bool
    agent_socket: str
    pkcs11_provider: str
    profile_option_keys: tuple[str, ...]
    render_source: str

    def to_dict(self) -> dict[str, object]:
        return {
            "enabled": self.enabled,
            "provider_label": self.provider_label,
            "provider_key": self.provider_key,
            "certificate_id": self.certificate_id,
            "certificate_label": self.certificate_label,
            "public_key": self.public_key,
            "add_to_mobagent": self.add_to_mobagent,
            "agent_socket": self.agent_socket,
            "pkcs11_provider": self.pkcs11_provider,
            "profile_option_keys": list(self.profile_option_keys),
            "render_source": self.render_source,
        }


@dataclass(frozen=True, slots=True)
class MobaConnectedTextEditorState:
    schema: str
    profile_name: str
    remote_path: str
    local_path: str
    syntax: str
    encoding: str
    remote_sha256: str
    opened_from_sftp_browser: bool
    source_browser_object: str
    source_table_object: str
    source_row_name: str
    source_row_index: int
    editor_tab_object: str
    editor_object: str
    save_action_object: str
    diff_action_object: str
    open_signal: str
    save_signal: str
    diff_signal: str
    open_command: tuple[str, ...]
    open_batch_commands: tuple[str, ...]
    save_command: tuple[str, ...]
    save_batch_commands: tuple[str, ...]
    conflict_policy: str
    preview_text: str
    render_source: str

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "profile": self.profile_name,
            "remote_path": self.remote_path,
            "local_path": self.local_path,
            "syntax": self.syntax,
            "encoding": self.encoding,
            "remote_sha256": self.remote_sha256,
            "opened_from_sftp_browser": self.opened_from_sftp_browser,
            "source_browser_object": self.source_browser_object,
            "source_table_object": self.source_table_object,
            "source_row_name": self.source_row_name,
            "source_row_index": self.source_row_index,
            "editor_tab_object": self.editor_tab_object,
            "editor_object": self.editor_object,
            "save_action_object": self.save_action_object,
            "diff_action_object": self.diff_action_object,
            "open_signal": self.open_signal,
            "save_signal": self.save_signal,
            "diff_signal": self.diff_signal,
            "open_command": list(self.open_command),
            "open_batch_commands": list(self.open_batch_commands),
            "save_command": list(self.save_command),
            "save_batch_commands": list(self.save_batch_commands),
            "conflict_policy": self.conflict_policy,
            "preview_text": self.preview_text,
            "render_source": self.render_source,
        }


@dataclass(frozen=True, slots=True)
class MobaConnectedSessionState:
    profile_name: str
    target: str
    connection_label: str
    remote_path: str
    follow_terminal_folder: bool
    file_entries: tuple[RemoteFileEntry, ...]
    sftp_list_plan: SftpBatchPlan
    follow_folder_plan: SftpBatchPlan
    monitoring_plan: RemoteMonitoringPlan
    monitoring: RemoteMonitoringSnapshot
    banner: SshConnectionBanner
    ssh_browser_state: MobaConnectedSshBrowserState
    smartcard_selection: MobaSmartCardSelectionState
    text_editor: MobaConnectedTextEditorState
    terminal_transcript: tuple[MobaTerminalTranscriptLine, ...]
    state_source: str = "live"
    connection_phase: str = "connecting"
    ssh_connection_key: str = field(default="", repr=False)

    def to_dict(self) -> dict[str, object]:
        return {
            "profile_name": self.profile_name,
            "target": self.target,
            "connection_label": self.connection_label,
            "remote_path": self.remote_path,
            "follow_terminal_folder": self.follow_terminal_folder,
            "file_entries": [item.to_dict() for item in self.file_entries],
            "sftp_list_plan": {
                "command": self.sftp_list_plan.command,
                "batch_commands": self.sftp_list_plan.batch_commands,
            },
            "follow_folder_plan": {
                "command": self.follow_folder_plan.command,
                "batch_commands": self.follow_folder_plan.batch_commands,
            },
            "monitoring_plan": self.monitoring_plan.to_dict(),
            "monitoring": self.monitoring.to_dict(),
            "ssh_browser_state": self.ssh_browser_state.to_dict(),
            "smartcard_selection": self.smartcard_selection.to_dict(),
            "text_editor": self.text_editor.to_dict(),
            "telemetry_cells": [cell.to_dict() for cell in moba_telemetry_cells(self)],
            "connected_route": moba_connected_session_route(self).to_dict(),
            "identity_route": moba_connected_session_identity_route(self).to_dict(),
            "session_action_route": moba_connected_session_action_route(self).to_dict(),
            "sftp_terminal_folder_route": moba_sftp_terminal_folder_route(self).to_dict(),
            "banner": self.banner.to_dict(),
            "terminal_transcript": [line.to_dict() for line in self.terminal_transcript],
            "state_source": self.state_source,
            "connection_phase": self.connection_phase,
        }


@dataclass(frozen=True, slots=True)
class MobaConnectedSessionRoute:
    key: str
    route_role: str
    active_tab_key: str
    active_tab_label: str
    reference_tab_label: str
    active_tab_object: str
    connected_panel_object: str
    left_dock_object: str
    sftp_browser_object: str
    sftp_path_object: str
    sftp_table_object: str
    ssh_banner_object: str
    terminal_area_object: str
    terminal_output_object: str
    telemetry_bar_object: str
    telemetry_identity_cell_key: str
    target: str
    remote_path: str
    tab_label_property: str
    target_property: str
    remote_path_property: str
    render_source: str

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "route_role": self.route_role,
            "active_tab_key": self.active_tab_key,
            "active_tab_label": self.active_tab_label,
            "reference_tab_label": self.reference_tab_label,
            "active_tab_object": self.active_tab_object,
            "connected_panel_object": self.connected_panel_object,
            "left_dock_object": self.left_dock_object,
            "sftp_browser_object": self.sftp_browser_object,
            "sftp_path_object": self.sftp_path_object,
            "sftp_table_object": self.sftp_table_object,
            "ssh_banner_object": self.ssh_banner_object,
            "terminal_area_object": self.terminal_area_object,
            "terminal_output_object": self.terminal_output_object,
            "telemetry_bar_object": self.telemetry_bar_object,
            "telemetry_identity_cell_key": self.telemetry_identity_cell_key,
            "target": self.target,
            "remote_path": self.remote_path,
            "tab_label_property": self.tab_label_property,
            "target_property": self.target_property,
            "remote_path_property": self.remote_path_property,
            "render_source": self.render_source,
        }


@dataclass(frozen=True, slots=True)
class MobaConnectedSessionIdentityRoute:
    key: str
    route_role: str
    window_title: str
    active_tab_label: str
    reference_tab_label: str
    banner_target: str
    web_console_line: str
    terminal_prompt: str
    telemetry_target: str
    target_endpoint: str
    remote_path: str
    window_title_property: str
    banner_target_property: str
    terminal_prompt_property: str
    telemetry_target_property: str
    render_source: str

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "route_role": self.route_role,
            "window_title": self.window_title,
            "active_tab_label": self.active_tab_label,
            "reference_tab_label": self.reference_tab_label,
            "banner_target": self.banner_target,
            "web_console_line": self.web_console_line,
            "terminal_prompt": self.terminal_prompt,
            "telemetry_target": self.telemetry_target,
            "target_endpoint": self.target_endpoint,
            "remote_path": self.remote_path,
            "window_title_property": self.window_title_property,
            "banner_target_property": self.banner_target_property,
            "terminal_prompt_property": self.terminal_prompt_property,
            "telemetry_target_property": self.telemetry_target_property,
            "render_source": self.render_source,
        }


@dataclass(frozen=True, slots=True)
class MobaConnectedSessionActionRoute:
    key: str
    route_role: str
    profile_name: str
    target: str
    active_tab_key: str
    active_tab_label: str
    reference_tab_label: str
    tabs_object: str
    tab_bar_object: str
    reference_tab_role: str
    menu_object: str
    action_object: str
    expected_action_keys: tuple[str, ...]
    expected_action_labels: tuple[str, ...]
    expected_action_count: int
    always_enabled_action_keys: tuple[str, ...]
    conditional_enabled_action_keys: tuple[str, ...]
    action_key_property: str
    action_label_property: str
    action_enabled_property: str
    captured_property: str
    captured_tab_property: str
    captured_action_keys_property: str
    captured_action_labels_property: str
    captured_action_count_property: str
    captured_enabled_keys_property: str
    captured_disabled_keys_property: str
    render_source: str

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "route_role": self.route_role,
            "profile_name": self.profile_name,
            "target": self.target,
            "active_tab_key": self.active_tab_key,
            "active_tab_label": self.active_tab_label,
            "reference_tab_label": self.reference_tab_label,
            "tabs_object": self.tabs_object,
            "tab_bar_object": self.tab_bar_object,
            "reference_tab_role": self.reference_tab_role,
            "menu_object": self.menu_object,
            "action_object": self.action_object,
            "expected_action_keys": list(self.expected_action_keys),
            "expected_action_labels": list(self.expected_action_labels),
            "expected_action_count": self.expected_action_count,
            "always_enabled_action_keys": list(self.always_enabled_action_keys),
            "conditional_enabled_action_keys": list(self.conditional_enabled_action_keys),
            "action_key_property": self.action_key_property,
            "action_label_property": self.action_label_property,
            "action_enabled_property": self.action_enabled_property,
            "captured_property": self.captured_property,
            "captured_tab_property": self.captured_tab_property,
            "captured_action_keys_property": self.captured_action_keys_property,
            "captured_action_labels_property": self.captured_action_labels_property,
            "captured_action_count_property": self.captured_action_count_property,
            "captured_enabled_keys_property": self.captured_enabled_keys_property,
            "captured_disabled_keys_property": self.captured_disabled_keys_property,
            "render_source": self.render_source,
        }


@dataclass(frozen=True, slots=True)
class MobaSftpTerminalFolderRoute:
    key: str
    route_role: str
    terminal_area_object: str
    terminal_output_object: str
    source_control_object: str
    target_browser_object: str
    target_path_object: str
    target_table_object: str
    parent_row_label: str
    selected_row_kind: str
    remote_path: str
    list_command: str
    follow_enabled: bool
    path_property: str
    plan_property: str
    enabled_property: str
    row_route_property: str
    render_source: str

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "route_role": self.route_role,
            "terminal_area_object": self.terminal_area_object,
            "terminal_output_object": self.terminal_output_object,
            "source_control_object": self.source_control_object,
            "target_browser_object": self.target_browser_object,
            "target_path_object": self.target_path_object,
            "target_table_object": self.target_table_object,
            "parent_row_label": self.parent_row_label,
            "selected_row_kind": self.selected_row_kind,
            "remote_path": self.remote_path,
            "list_command": self.list_command,
            "follow_enabled": self.follow_enabled,
            "path_property": self.path_property,
            "plan_property": self.plan_property,
            "enabled_property": self.enabled_property,
            "row_route_property": self.row_route_property,
            "render_source": self.render_source,
        }


def build_moba_connected_session_state(
    profile: Profile,
    *,
    remote_path: str = "/",
    terminal_cwd: str | None = None,
    follow_terminal_folder: bool = True,
    sftp_listing: str = "",
    monitoring_output: str = "",
    ssh_browser_preferences: object | Mapping[str, object] | None = None,
    preview_sample_data: bool = False,
) -> MobaConnectedSessionState:
    _require_ssh_browser_profile(profile)
    selected_path = normalise_remote_path(terminal_cwd if follow_terminal_folder and terminal_cwd else remote_path)
    parsed_entries = tuple(parse_sftp_ls_output(sftp_listing, directory=selected_path))
    parsed_monitoring = parse_remote_monitoring_output(monitoring_output)
    if preview_sample_data:
        entries = parsed_entries or tuple(default_remote_file_entries(selected_path))
        monitoring = parsed_monitoring or default_remote_monitoring_snapshot(profile)
        transcript = build_moba_terminal_transcript(profile, selected_path)
        state_source = "preview-sample"
        connection_phase = "preview"
    else:
        entries = parsed_entries
        monitoring = parsed_monitoring or unavailable_remote_monitoring_snapshot()
        transcript = ()
        has_runtime_evidence = bool(sftp_listing.strip()) or parsed_monitoring is not None
        state_source = "runtime-observed" if has_runtime_evidence else "live"
        connection_phase = "connected-observed" if has_runtime_evidence else "connecting"
    return MobaConnectedSessionState(
        profile_name=profile.name,
        target=profile.display_target,
        connection_label=moba_connected_profile_label(profile),
        remote_path=selected_path,
        follow_terminal_folder=follow_terminal_folder,
        file_entries=entries,
        sftp_list_plan=build_sftp_list_plan(profile, selected_path, client_format=True),
        follow_folder_plan=build_follow_terminal_folder_plan(profile, selected_path),
        monitoring_plan=build_remote_monitoring_plan(profile),
        monitoring=monitoring,
        banner=build_ssh_connection_banner(profile),
        ssh_browser_state=build_connected_ssh_browser_state(ssh_browser_preferences),
        smartcard_selection=build_moba_smartcard_selection_state(profile.options),
        text_editor=build_moba_connected_text_editor_state(profile, selected_path, entries),
        terminal_transcript=transcript,
        state_source=state_source,
        connection_phase=connection_phase,
        ssh_connection_key=ssh_connection_key(profile),
    )


def moba_connected_profile_label(profile: Profile) -> str:
    target = moba_connected_profile_target(profile)
    if profile.username:
        return f"{target} ({profile.username})"
    return target


def moba_connected_profile_target(profile: Profile) -> str:
    if profile.host:
        if profile.port and profile.port not in {22}:
            return f"{profile.host}:{profile.port}"
        return profile.host
    return profile.display_target


def moba_connected_tab_label(state: MobaConnectedSessionState, *, ordinal: int | None = None) -> str:
    if ordinal is None:
        return state.connection_label
    return f"{ordinal}. {state.connection_label}"


def moba_connected_window_title(state: MobaConnectedSessionState) -> str:
    return state.connection_label


def moba_connected_session_route(state: MobaConnectedSessionState) -> MobaConnectedSessionRoute:
    return MobaConnectedSessionRoute(
        key="moba-active-connected-session-route",
        route_role="active-tab-to-connected-workspace",
        active_tab_key="active-session",
        active_tab_label=moba_connected_tab_label(state),
        reference_tab_label=moba_connected_tab_label(state, ordinal=7),
        active_tab_object="sessionTabs",
        connected_panel_object="mobaConnectedSession",
        left_dock_object="mobaConnectedLeftDock",
        sftp_browser_object="mobaSftpBrowser",
        sftp_path_object="mobaSftpPath",
        sftp_table_object="mobaSftpFileTable",
        ssh_banner_object="mobaSshBanner",
        terminal_area_object="mobaTerminalArea",
        terminal_output_object="terminalOutput",
        telemetry_bar_object="mobaTelemetryBar",
        telemetry_identity_cell_key="target",
        target=state.target,
        remote_path=state.remote_path,
        tab_label_property="mobaConnectedRouteActiveTabLabel",
        target_property="mobaConnectedRouteTarget",
        remote_path_property="mobaConnectedRouteRemotePath",
        render_source="connected-session-state",
    )


def moba_connected_session_identity_route(state: MobaConnectedSessionState) -> MobaConnectedSessionIdentityRoute:
    transcript_by_key = {line.key: line.text for line in state.terminal_transcript}
    telemetry_by_key = {cell.key: cell.display_text for cell in moba_telemetry_cells(state)}
    return MobaConnectedSessionIdentityRoute(
        key="moba-connected-session-identity-route",
        route_role="title-tab-banner-terminal-telemetry-identity",
        window_title=moba_connected_window_title(state),
        active_tab_label=moba_connected_tab_label(state),
        reference_tab_label=moba_connected_tab_label(state, ordinal=7),
        banner_target=state.banner.title,
        web_console_line=transcript_by_key.get("web-console", ""),
        terminal_prompt=transcript_by_key.get("prompt-ready", ""),
        telemetry_target=telemetry_by_key.get("target", ""),
        target_endpoint=state.target,
        remote_path=state.remote_path,
        window_title_property="mobaConnectedIdentityWindowTitle",
        banner_target_property="mobaConnectedIdentityBannerTarget",
        terminal_prompt_property="mobaConnectedIdentityTerminalPrompt",
        telemetry_target_property="mobaConnectedIdentityTelemetryTarget",
        render_source="connected-session-state",
    )


MOBA_CONNECTED_SESSION_ACTION_KEYS = (
    "new-local-terminal",
    "split-horizontal",
    "split-vertical",
    "duplicate-tab",
    "open-sftp-same-parameters",
    "close-tab",
    "close-other-tabs",
    "recover-previous-sessions",
)
MOBA_CONNECTED_SESSION_ACTION_LABELS = (
    "New local terminal",
    "Split horizontal",
    "Split vertical",
    "Duplicate tab",
    "Open SFTP with same parameters",
    "Close tab",
    "Close other tabs",
    "Recover previous sessions",
)
MOBA_CONNECTED_SESSION_ALWAYS_ENABLED_ACTION_KEYS = (
    "new-local-terminal",
    "split-horizontal",
    "split-vertical",
    "duplicate-tab",
    "open-sftp-same-parameters",
    "close-tab",
    "recover-previous-sessions",
)
MOBA_CONNECTED_SESSION_CONDITIONAL_ENABLED_ACTION_KEYS = ("close-other-tabs",)


def moba_connected_session_action_route(state: MobaConnectedSessionState) -> MobaConnectedSessionActionRoute:
    return MobaConnectedSessionActionRoute(
        key="moba-connected-session-actions-route",
        route_role="active-connected-tab-context-session-actions",
        profile_name=state.profile_name,
        target=state.target,
        active_tab_key="active-session",
        active_tab_label=moba_connected_tab_label(state),
        reference_tab_label=moba_connected_tab_label(state, ordinal=7),
        tabs_object="sessionTabs",
        tab_bar_object="sessionTabBar",
        reference_tab_role="terminal",
        menu_object="mobaConnectedSessionTabContextMenu",
        action_object="mobaConnectedSessionTabContextAction",
        expected_action_keys=MOBA_CONNECTED_SESSION_ACTION_KEYS,
        expected_action_labels=MOBA_CONNECTED_SESSION_ACTION_LABELS,
        expected_action_count=len(MOBA_CONNECTED_SESSION_ACTION_KEYS),
        always_enabled_action_keys=MOBA_CONNECTED_SESSION_ALWAYS_ENABLED_ACTION_KEYS,
        conditional_enabled_action_keys=MOBA_CONNECTED_SESSION_CONDITIONAL_ENABLED_ACTION_KEYS,
        action_key_property="sessionTabContextActionKey",
        action_label_property="sessionTabContextActionLabel",
        action_enabled_property="sessionTabContextActionEnabled",
        captured_property="mobaConnectedSessionActionCaptured",
        captured_tab_property="mobaConnectedSessionActionCapturedTab",
        captured_action_keys_property="mobaConnectedSessionActionKeys",
        captured_action_labels_property="mobaConnectedSessionActionLabels",
        captured_action_count_property="mobaConnectedSessionActionCount",
        captured_enabled_keys_property="mobaConnectedSessionActionEnabledKeys",
        captured_disabled_keys_property="mobaConnectedSessionActionDisabledKeys",
        render_source="connected-session-state",
    )


def moba_sftp_terminal_folder_route(state: MobaConnectedSessionState) -> MobaSftpTerminalFolderRoute:
    return MobaSftpTerminalFolderRoute(
        key="moba-sftp-terminal-folder-route",
        route_role="terminal-cwd-follow-checkbox-to-sftp-path-and-rows",
        terminal_area_object="mobaTerminalArea",
        terminal_output_object="terminalOutput",
        source_control_object="mobaFollowTerminalFolder",
        target_browser_object="mobaSftpBrowser",
        target_path_object="mobaSftpPath",
        target_table_object="mobaSftpFileTable",
        parent_row_label="..",
        selected_row_kind="parent-dir",
        remote_path=state.remote_path,
        list_command=state.follow_folder_plan.printable_batch(),
        follow_enabled=state.follow_terminal_folder,
        path_property="mobaSftpTerminalFolderRoutePath",
        plan_property="mobaSftpTerminalFolderRoutePlan",
        enabled_property="mobaSftpTerminalFolderRouteEnabled",
        row_route_property="mobaSftpTerminalFolderRouteKey",
        render_source="connected-session-state",
    )


def moba_connected_text_editor_route(state: MobaConnectedSessionState) -> MobaConnectedTextEditorState:
    return state.text_editor


def build_moba_terminal_transcript(profile: Profile, remote_path: str) -> tuple[MobaTerminalTranscriptLine, ...]:
    target = moba_connected_profile_target(profile)
    username = profile.username or "operator"
    host_alias = target.split(":", maxsplit=1)[0].split(".", maxsplit=1)[0] or "remote"
    _normalized_path = normalise_remote_path(remote_path)
    return (
        MobaTerminalTranscriptLine("web-console", f"Web console: https://{target}:9090/ or https://192.0.2.10:9090/", "info"),
        MobaTerminalTranscriptLine("spacer", "", "spacer"),
        MobaTerminalTranscriptLine("last-login", "Last login: Sat Jun  6 05:27:50 2026", "info"),
        MobaTerminalTranscriptLine("prompt-ready", f"[{username}@{host_alias} ~]$ ", "command"),
        )


MOBA_CONNECTED_TAB_CHROME_GEOMETRY: tuple[MobaConnectedTabChromeGeometry, ...] = (
    MobaConnectedTabChromeGeometry(
        key="home",
        width=42,
        height=22,
        corner_radius=2,
        icon_x=8,
        icon_y=5,
        icon_size=12,
        label_x=26,
        label_y=7,
        close_right_offset=16,
        close_y=6,
        plus_x=11,
        plus_y=3,
        gap_after=4,
    ),
    MobaConnectedTabChromeGeometry(
        key="inactive-session",
        width=226,
        height=22,
        corner_radius=2,
        icon_x=8,
        icon_y=5,
        icon_size=12,
        label_x=26,
        label_y=7,
        close_right_offset=16,
        close_y=6,
        plus_x=11,
        plus_y=3,
        gap_after=4,
    ),
    MobaConnectedTabChromeGeometry(
        key="active-session",
        width=258,
        height=22,
        corner_radius=2,
        icon_x=8,
        icon_y=5,
        icon_size=12,
        label_x=26,
        label_y=7,
        close_right_offset=16,
        close_y=6,
        plus_x=11,
        plus_y=3,
        gap_after=4,
    ),
    MobaConnectedTabChromeGeometry(
        key="new-session",
        width=32,
        height=22,
        corner_radius=2,
        icon_x=8,
        icon_y=5,
        icon_size=12,
        label_x=26,
        label_y=7,
        close_right_offset=16,
        close_y=6,
        plus_x=11,
        plus_y=3,
        gap_after=4,
    ),
)


def moba_connected_tab_chrome_geometry_items() -> tuple[MobaConnectedTabChromeGeometry, ...]:
    return MOBA_CONNECTED_TAB_CHROME_GEOMETRY


def moba_connected_tab_chrome_geometry_for(key: str) -> MobaConnectedTabChromeGeometry:
    for geometry in MOBA_CONNECTED_TAB_CHROME_GEOMETRY:
        if geometry.key == key:
            return geometry
    raise KeyError(key)


def moba_connected_tab_chrome_items(state: MobaConnectedSessionState) -> tuple[MobaConnectedTabChromeItem, ...]:
    home = moba_connected_tab_chrome_geometry_for("home")
    inactive = moba_connected_tab_chrome_geometry_for("inactive-session")
    active = moba_connected_tab_chrome_geometry_for("active-session")
    new_session = moba_connected_tab_chrome_geometry_for("new-session")
    return (
        MobaConnectedTabChromeItem(
            key="home",
            label="",
            icon_key="home",
            active=False,
            closeable=False,
            width=home.width,
            tooltip="Home",
        ),
        MobaConnectedTabChromeItem(
            key="inactive-session",
            label="6. jump.example.invalid (operator)",
            icon_key="terminal-key",
            active=False,
            closeable=True,
            width=inactive.width,
            tooltip="Inactive connected SSH tab",
        ),
        MobaConnectedTabChromeItem(
            key="active-session",
            label=moba_connected_tab_label(state, ordinal=7),
            icon_key="terminal-key",
            active=True,
            closeable=True,
            width=active.width,
            tooltip="Active connected SSH tab with SFTP browser",
        ),
        MobaConnectedTabChromeItem(
            key="new-session",
            label="+",
            icon_key="plus",
            active=False,
            closeable=False,
            width=new_session.width,
            tooltip="Open a new local terminal",
        ),
    )


def moba_telemetry_segments(state: MobaConnectedSessionState) -> tuple[MobaTelemetrySegment, ...]:
    monitoring = state.monitoring
    target_label = "Connected target" if state.connection_phase == "connected-observed" else "Target"
    cpu = f"{monitoring.cpu_percent}%" if monitoring.cpu_percent is not None else "Unavailable"
    net_up = f"{monitoring.net_up_mbps:.2f} Mb/s" if monitoring.net_up_mbps is not None else "Unavailable"
    net_down = (
        f"{monitoring.net_down_mbps:.2f} Mb/s" if monitoring.net_down_mbps is not None else "Unavailable"
    )
    connections = str(monitoring.connection_count) if monitoring.connection_count is not None else "Unavailable"
    processes = str(monitoring.process_count) if monitoring.process_count is not None else "Unavailable"
    segments = [
        MobaTelemetrySegment("target", "host", target_label, state.target),
        MobaTelemetrySegment("cpu", "cpu", "CPU usage", cpu),
        MobaTelemetrySegment("memory", "memory", "Memory usage", monitoring.memory_label),
        MobaTelemetrySegment("disk", "disk", "Disk usage", monitoring.disk_label),
        MobaTelemetrySegment("net-up", "upload", "Network upload", net_up),
        MobaTelemetrySegment("net-down", "download", "Network download", net_down),
        MobaTelemetrySegment("connections", "connection", "Host TCP sockets", connections),
        MobaTelemetrySegment("processes", "process", "Remote processes", processes),
    ]
    if monitoring.uptime_seconds is not None:
        segments.append(
            MobaTelemetrySegment(
                "uptime",
                "process",
                "Uptime",
                monitoring.uptime_label,
            )
        )
    if monitoring.session_count is not None:
        segments.append(
            MobaTelemetrySegment(
                "sessions",
                "connection",
                "Sessions",
                str(monitoring.session_count),
            )
        )
    if monitoring.filesystem_usage:
        segments.append(
            MobaTelemetrySegment(
                "filesystems",
                "disk",
                "Filesystems",
                monitoring.filesystem_label,
            )
        )
    return tuple(segments)


def moba_telemetry_cells(state: MobaConnectedSessionState) -> tuple[MobaTelemetryCell, ...]:
    connections = state.monitoring.connection_count
    display_by_key = {
        "target": moba_telemetry_target_display(state),
        "connections": (
            f"TCP sockets: {connections}" if connections is not None else "TCP sockets: unavailable"
        ),
        "uptime": state.monitoring.uptime_label,
        "sessions": (
            f"Sessions: {state.monitoring.session_count}"
            if state.monitoring.session_count is not None
            else "Sessions: unavailable"
        ),
        "filesystems": state.monitoring.filesystem_label,
    }
    return tuple(
        MobaTelemetryCell(
            key=segment.key,
            icon_key=segment.icon_key,
            icon_accent=MOBA_TELEMETRY_ICON_ACCENTS[segment.icon_key],
            icon_size=MOBA_TELEMETRY_ICON_SIZE,
            label=segment.label,
            value=segment.value,
            display_text=display_by_key.get(segment.key, segment.value),
            width=MOBA_TELEMETRY_CELL_WIDTHS[segment.key],
        )
        for segment in moba_telemetry_segments(state)
    )


def moba_telemetry_cell_geometry(
    keys: tuple[str, ...] | None = None,
) -> tuple[MobaTelemetryCellGeometry, ...]:
    x = MOBA_TELEMETRY_START_X
    geometry: list[MobaTelemetryCellGeometry] = []
    geometry_keys = (
        keys
        if keys is not None
        else tuple(MOBA_TELEMETRY_BASE_CELL_WIDTHS)
    )
    for key in geometry_keys:
        width = MOBA_TELEMETRY_CELL_WIDTHS[key]
        geometry.append(
            MobaTelemetryCellGeometry(
                key=key,
                static_x=x,
                static_y=MOBA_TELEMETRY_CELL_Y,
                width=width,
                height=MOBA_TELEMETRY_CELL_HEIGHT,
                icon_x=MOBA_TELEMETRY_ICON_X,
                icon_y=MOBA_TELEMETRY_ICON_Y,
                icon_size=MOBA_TELEMETRY_ICON_SIZE,
                label_x=MOBA_TELEMETRY_LABEL_X,
                label_y=MOBA_TELEMETRY_LABEL_Y,
                label_font_size=MOBA_TELEMETRY_LABEL_FONT_SIZE,
                separator_top=MOBA_TELEMETRY_SEPARATOR_TOP,
                separator_bottom=MOBA_TELEMETRY_SEPARATOR_BOTTOM,
            )
        )
        x += width
    return tuple(geometry)


def moba_telemetry_cell_geometry_for(key: str) -> MobaTelemetryCellGeometry:
    for geometry in moba_telemetry_cell_geometry(tuple(MOBA_TELEMETRY_CELL_WIDTHS)):
        if geometry.key == key:
            return geometry
    raise KeyError(key)


def moba_telemetry_port(state: MobaConnectedSessionState) -> str:
    _prefix, separator, suffix = state.target.rpartition(":")
    if separator and suffix.isdigit():
        return suffix
    return "22"


def moba_telemetry_target_display(state: MobaConnectedSessionState) -> str:
    _prefix, separator, suffix = state.target.rpartition(":")
    if separator and suffix.isdigit():
        return state.target
    return f"{state.target}:{moba_telemetry_port(state)}"


def build_follow_terminal_folder_plan(profile: Profile, terminal_cwd: str) -> SftpBatchPlan:
    _require_ssh_browser_profile(profile)
    return build_sftp_list_plan(profile, normalise_remote_path(terminal_cwd), client_format=True)


def build_same_parameters_sftp_plan(profile: Profile) -> LaunchPlan:
    _require_ssh_browser_profile(profile)
    return build_sftp_interactive_plan(profile)


def build_remote_monitoring_plan(profile: Profile) -> RemoteMonitoringPlan:
    _require_ssh_browser_profile(profile)
    ssh_profile = replace_dataclass(
        profile, protocol="ssh", tunnels=[],
        options={**profile.options, "x11": "false", "agent_forward": "false", "forward_agent": "false"},
    )
    plan = build_launch_plan(ssh_profile)
    # OpenSSH joins command arguments with spaces before invoking the login
    # shell. Quote the script for that shell, not for the local process.
    remote_command = f"sh -c {shlex.quote(REMOTE_MONITORING_SCRIPT)}"
    return RemoteMonitoringPlan(
        profile_name=profile.name,
        command=[*plan.command[:-1], "-T", "-x", "-a", "-o", "ClearAllForwardings=yes",
                 "-o", "RemoteCommand=none", plan.command[-1], remote_command],
        notes=[
            "Agentless remote monitoring uses the existing SSH transport.",
            "The command reads portable best-effort procfs, df, process, session, uptime, and filesystem data when available.",
            "Network throughput is sampled once for 200 ms and emitted as one machine-readable record.",
            *plan.notes,
        ],
    )


def build_ssh_connection_banner(profile: Profile) -> SshConnectionBanner:
    _require_ssh_browser_profile(profile)
    options = {key.lower(): value.lower() for key, value in profile.options.items()}
    direct_ssh = not any(key in options for key in ("proxy_jump", "proxy_command", "jump_host"))
    compression = options.get("compression", "true") not in {"0", "false", "no", "off"}
    browser = options.get("ssh_browser", "true") not in {"0", "false", "no", "off"}
    smartcard_auth = _moba_smartcard_auth_enabled(profile.options)
    x11_value = options.get("x11", "false")
    if x11_value in {"1", "true", "yes", "on"}:
        x11 = "enabled"
    elif x11_value in {"trusted", "yes-trusted"}:
        x11 = "trusted"
    else:
        x11 = "disabled or not supported by server"
    return SshConnectionBanner(
        title=moba_connected_profile_target(profile),
        direct_ssh=direct_ssh,
        ssh_compression=compression,
        smartcard_auth=smartcard_auth,
        ssh_browser=browser,
        x11_forwarding=x11,
        smartcard_provider=_moba_smartcard_provider_label(profile.options) if smartcard_auth else "",
    )


def build_connected_ssh_browser_state(
    preferences: object | Mapping[str, object] | None = None,
) -> MobaConnectedSshBrowserState:
    location = _connected_ssh_browser_location(
        _preference_value(preferences, "location", MOBA_CONNECTED_SSH_BROWSER_DEFAULT_LOCATION)
    )
    raw_columns = _preference_value(preferences, "column_widths", MOBA_CONNECTED_SSH_BROWSER_DEFAULT_COLUMNS)
    column_widths = _connected_ssh_browser_columns(raw_columns)
    overwrite_confirmation = bool(_preference_value(preferences, "overwrite_confirmation", True))
    return MobaConnectedSshBrowserState(
        location=location,
        column_widths=column_widths,
        overwrite_confirmation=overwrite_confirmation,
        terminal_visible=True,
        browser_visible=location != "hidden",
        render_source="ssh-browser-preferences" if preferences is not None else "connected-session-default",
    )


def build_moba_smartcard_selection_state(options: Mapping[str, str]) -> MobaSmartCardSelectionState:
    normalized = {str(key).lower(): str(value).strip() for key, value in options.items()}
    enabled = _moba_smartcard_auth_enabled(options)
    provider_key = _first_option(
        normalized,
        "smartcard_provider",
        "smart_card_provider",
        "pkcs11_provider",
        "smartcard_pkcs11_provider",
        "smart_card_pkcs11_provider",
    )
    certificate_id = _first_option(
        normalized,
        "smartcard_certificate_id",
        "smart_card_certificate_id",
        "smartcard_cert_id",
    )
    certificate_label = _first_option(normalized, "smartcard_certificate_label", "smart_card_certificate_label")
    public_key = _first_option(normalized, "smartcard_public_key", "smart_card_public_key")
    agent_socket = _first_option(normalized, "identity_agent", "ssh_identity_agent", "mobagent_socket")
    pkcs11_provider = _first_option(normalized, "pkcs11_provider", "smartcard_pkcs11_provider", "smart_card_pkcs11_provider")
    interesting = MOBA_SMARTCARD_BOOLEAN_KEYS | MOBA_SMARTCARD_MARKER_KEYS | {
        "smartcard_certificate_id",
        "smart_card_certificate_id",
        "smartcard_cert_id",
        "smartcard_certificate_label",
        "smart_card_certificate_label",
        "smartcard_public_key",
        "smart_card_public_key",
    }
    return MobaSmartCardSelectionState(
        enabled=enabled,
        provider_label=_moba_smartcard_provider_label(options) if enabled else "",
        provider_key=provider_key,
        certificate_id=certificate_id,
        certificate_label=certificate_label or certificate_id,
        public_key=public_key,
        add_to_mobagent=_option_enabled(normalized, "add_smartcard_to_mobagent", "mobagent_smartcard"),
        agent_socket=agent_socket,
        pkcs11_provider=pkcs11_provider,
        profile_option_keys=tuple(sorted(key for key in normalized if key in interesting or key.startswith("smartcard_"))),
        render_source="profile-options",
    )


def build_moba_connected_text_editor_state(
    profile: Profile,
    remote_path: str,
    file_entries: tuple[RemoteFileEntry, ...],
) -> MobaConnectedTextEditorState:
    selected_entry, row_index = _default_text_editor_entry(file_entries)
    selected_name = selected_entry.name if selected_entry is not None else "README.txt"
    remote_file = _join_remote_file_path(remote_path, selected_name)
    plan = build_moba_text_editor_tab_plan(profile, remote_file)
    return _connected_text_editor_state_from_plan(
        plan,
        source_row_name=selected_name,
        source_row_index=row_index,
    )


def _connected_text_editor_state_from_plan(
    plan: MobaTextEditorTabPlan,
    *,
    source_row_name: str,
    source_row_index: int,
) -> MobaConnectedTextEditorState:
    return MobaConnectedTextEditorState(
        schema=plan.schema,
        profile_name=plan.profile_name,
        remote_path=plan.remote_path,
        local_path=plan.local_path,
        syntax=plan.syntax,
        encoding=plan.encoding,
        remote_sha256=plan.remote_sha256,
        opened_from_sftp_browser=plan.opened_from_sftp_browser,
        source_browser_object="mobaSftpBrowser",
        source_table_object="mobaSftpFileTable",
        source_row_name=source_row_name,
        source_row_index=source_row_index,
        editor_tab_object="mobaTextEditorTab",
        editor_object="mobaTextEditor",
        save_action_object="mobaTextEditorSaveAction",
        diff_action_object="mobaTextEditorDiffAction",
        open_signal="itemDoubleClicked",
        save_signal="clicked",
        diff_signal="clicked",
        open_command=tuple(plan.download_plan.command),
        open_batch_commands=tuple(plan.download_plan.batch_commands),
        save_command=tuple(plan.save_plan.command),
        save_batch_commands=tuple(plan.save_plan.batch_commands),
        conflict_policy=plan.conflict_policy,
        preview_text=_connected_text_editor_preview(plan.syntax, plan.remote_path),
        render_source="connected-sftp-browser-text-editor",
    )


def _moba_smartcard_auth_enabled(options: Mapping[str, str]) -> bool:
    normalized = {str(key).lower(): str(value).strip().lower() for key, value in options.items()}
    for key in MOBA_SMARTCARD_BOOLEAN_KEYS:
        value = normalized.get(key)
        if value is not None:
            return value not in {"0", "disabled", "false", "no", "off"}
    return any(normalized.get(key) for key in MOBA_SMARTCARD_MARKER_KEYS)


def _moba_smartcard_provider_label(options: Mapping[str, str]) -> str:
    normalized = {str(key).lower(): str(value).strip() for key, value in options.items()}
    for key in (
        "smartcard_provider",
        "smart_card_provider",
        "pkcs11_provider",
        "smartcard_pkcs11_provider",
        "smart_card_pkcs11_provider",
    ):
        value = normalized.get(key)
        if not value:
            continue
        lowered = value.lower()
        if lowered in MOBA_SMARTCARD_PROVIDER_ALIASES:
            return MOBA_SMARTCARD_PROVIDER_ALIASES[lowered]
        if lowered.startswith("pkcs11:") or "pkcs11" in lowered:
            return "PKCS#11 provider"
        return "provider"
    if any(normalized.get(key) for key in ("identity_agent", "ssh_identity_agent", "mobagent_socket")):
        return "agent handoff"
    if any(
        normalized.get(key)
        for key in (
            "certificate_file",
            "ssh_certificate_file",
            "smartcard_certificate_file",
            "smart_card_certificate_file",
            "smartcard_cert_file",
        )
    ):
        return "certificate file"
    if any(normalized.get(key) for key in ("security_key_provider", "ssh_security_key_provider", "sk_provider")):
        return "security-key provider"
    return "requested"


def _preference_value(source: object | Mapping[str, object] | None, key: str, default: object) -> object:
    if source is None:
        return default
    if isinstance(source, Mapping):
        return source.get(key, default)
    return getattr(source, key, default)


def _connected_ssh_browser_location(value: object) -> str:
    location = safe.option_value(str(value), "connected SSH-browser location").lower()
    if location not in MOBA_CONNECTED_SSH_BROWSER_LOCATIONS:
        allowed = ", ".join(sorted(MOBA_CONNECTED_SSH_BROWSER_LOCATIONS))
        raise ValueError(f"connected SSH-browser location must be one of: {allowed}")
    return location


def _connected_ssh_browser_columns(value: object) -> dict[str, int]:
    if not isinstance(value, Mapping):
        raise ValueError("connected SSH-browser column_widths must be an object")
    columns = dict(MOBA_CONNECTED_SSH_BROWSER_DEFAULT_COLUMNS)
    for raw_key, raw_width in value.items():
        key = safe.option_value(str(raw_key), "connected SSH-browser column key").lower()
        if key not in MOBA_CONNECTED_SSH_BROWSER_DEFAULT_COLUMNS:
            allowed = ", ".join(MOBA_CONNECTED_SSH_BROWSER_DEFAULT_COLUMNS)
            raise ValueError(f"connected SSH-browser column key must be one of: {allowed}")
        width = int(raw_width)
        if not MOBA_CONNECTED_SSH_BROWSER_MIN_COLUMN_WIDTH <= width <= MOBA_CONNECTED_SSH_BROWSER_MAX_COLUMN_WIDTH:
            raise ValueError(
                "connected SSH-browser column width must be between "
                f"{MOBA_CONNECTED_SSH_BROWSER_MIN_COLUMN_WIDTH} and {MOBA_CONNECTED_SSH_BROWSER_MAX_COLUMN_WIDTH}"
            )
        columns[key] = width
    return columns


def _first_option(options: Mapping[str, str], *keys: str) -> str:
    for key in keys:
        value = options.get(key)
        if value:
            return safe.clean_text(value, key, allow_empty=True)
    return ""


def _option_enabled(options: Mapping[str, str], *keys: str) -> bool:
    value = _first_option(options, *keys).strip().lower()
    return bool(value and value not in {"0", "disabled", "false", "no", "off"})


def _default_text_editor_entry(entries: tuple[RemoteFileEntry, ...]) -> tuple[RemoteFileEntry | None, int]:
    fallback: tuple[RemoteFileEntry | None, int] = (None, -1)
    for index, entry in enumerate(entries, start=1):
        if entry.kind != "file" or entry.name == "..":
            continue
        if fallback[0] is None:
            fallback = (entry, index)
        if _looks_like_text_entry(entry.name):
            return entry, index
    return fallback


def _looks_like_text_entry(name: str) -> bool:
    path = PurePosixPath(name)
    lowered = path.name.lower()
    if lowered in {".bash_history", ".profile", "authorized_keys", "known_hosts", "ssh_config", "sshd_config"}:
        return True
    return path.suffix.lower() in {
        ".bash",
        ".conf",
        ".csv",
        ".css",
        ".html",
        ".ini",
        ".js",
        ".json",
        ".log",
        ".md",
        ".php",
        ".ps1",
        ".py",
        ".rb",
        ".rs",
        ".sh",
        ".sql",
        ".toml",
        ".txt",
        ".xml",
        ".yaml",
        ".yml",
    }


def _join_remote_file_path(remote_path: str, name: str) -> str:
    clean_name = safe.path_arg(name, "remote text editor file name")
    if clean_name in {"", ".."}:
        clean_name = "README.txt"
    base = PurePosixPath(normalise_remote_path(remote_path))
    return (base / clean_name).as_posix()


def _connected_text_editor_preview(syntax: str, remote_path: str) -> str:
    if syntax == "json":
        return '{\n  "status": "ok"\n}\n'
    if syntax in {"shell", "powershell"}:
        return "#!/usr/bin/env sh\nset -eu\n"
    if syntax in {"ini", "ssh-config", "systemd"}:
        return "[remote]\nenabled=true\n"
    if syntax == "log":
        return "2026-06-06T12:00:00Z service=remote status=ok\n"
    if syntax in {"markdown", "plain-text"}:
        return f"{PurePosixPath(remote_path).name}\n"
    return ""


def parse_sftp_ls_output(text: str, *, directory: str | None = None) -> list[RemoteFileEntry]:
    rows: list[RemoteFileEntry] = []
    prefix = f"{directory.rstrip('/')}/" if directory is not None else ""
    for raw in text.splitlines():
        parts = raw.split(maxsplit=7)
        if len(parts) < 8 or parts[0] == "total":
            continue
        # OpenSSH puts exactly one separator after the timestamp. The
        # rest of that field is the filename, including spaces at either end.
        tail = re.fullmatch(r"(\S+)[ \t](.*)", parts[7])
        if tail is None:
            continue
        permissions = parts[0]
        size = int(parts[4]) if parts[4].isdigit() else 0
        modified = f"{parts[5]} {parts[6]} {tail[1]}"
        name = tail[2].removeprefix(prefix)
        # OpenSSH can prefix every row with the requested directory. The
        # browser joins the row name to that directory when opening a file.
        if name in {"", ".", ".."} or (directory is not None and "/" in name):
            continue
        rows.append(
            RemoteFileEntry(
                name=name,
                kind="dir" if permissions.startswith("d") else "file",
                size_kb=max(1, size // 1024) if size else 0,
                modified=modified,
            )
        )
    return rows


def strip_monitoring_control_sequences(text: str) -> str:
    return re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))", "", text)


def parse_remote_monitoring_output(text: str) -> RemoteMonitoringSnapshot | None:
    # Background SSH output can contain a login banner, an authentication
    # prompt, or a PTY line wrap before the one machine-readable record.  Only
    # accept a record that starts with the monitor's CPU marker and carries at
    # least one additional metric; this prevents stale prompt text from being
    # published as a live bottom-bar snapshot.
    lines = strip_monitoring_control_sequences(text).splitlines()
    cpu_line_indexes = [
        index
        for index, line in enumerate(lines)
        if re.search(r"(?<![A-Za-z0-9_])cpu\s*=", line)
    ]
    if not cpu_line_indexes:
        return None
    candidate = "\n".join(lines[cpu_line_indexes[-1] :])
    values = {
        match.group("key"): match.group("value")
        for match in re.finditer(
            r"(?<![A-Za-z0-9_])(?P<key>cpu|mem_mb|disk_mb|load|users|connections|processes|net_up_mbps|net_down_mbps|uptime_seconds|sessions|mounts)\s*=\s*(?P<value>[^\s\r\n]*)",
            candidate,
        )
    }
    if "cpu" not in values or not any(
        key in values for key in ("mem_mb", "disk_mb", "users", "connections", "processes")
    ):
        return None
    mem_used, mem_total = _optional_pair_gb(values.get("mem_mb"))
    disk_used, disk_total = _optional_pair_gb(values.get("disk_mb"))
    load = values.get("load")
    return RemoteMonitoringSnapshot(
        cpu_percent=_optional_clamp_int(values.get("cpu"), 0, 100),
        memory_used_gb=mem_used,
        memory_total_gb=mem_total,
        disk_used_gb=disk_used,
        disk_total_gb=disk_total,
        net_up_mbps=_optional_float(values.get("net_up_mbps")),
        net_down_mbps=_optional_float(values.get("net_down_mbps")),
        connection_count=_optional_clamp_int(values.get("connections"), 0, 9999),
        process_count=_optional_clamp_int(values.get("processes"), 0, 99999),
        load_average=None if load == "-" else load,
        uptime_seconds=_optional_clamp_int(values.get("uptime_seconds"), 0, 31_536_000),
        session_count=_optional_clamp_int(values.get("sessions", values.get("users")), 0, 9999),
        filesystem_usage=_parse_filesystem_usage(values.get("mounts")),
    )


def default_remote_monitoring_snapshot(profile: Profile) -> RemoteMonitoringSnapshot:
    seed = sum(ord(char) for char in f"{profile.name}:{profile.display_target}")
    cpu = 1 + (seed % 18)
    processes = 120 + (seed % 85)
    return RemoteMonitoringSnapshot(
        cpu_percent=cpu,
        memory_used_gb=0.4 + ((seed % 4) * 0.1),
        memory_total_gb=7.5,
        disk_used_gb=2.2 + ((seed % 7) * 0.2),
        disk_total_gb=48.0,
        net_up_mbps=0.01,
        net_down_mbps=0.01,
        connection_count=1,
        process_count=processes,
        load_average=f"0.{cpu:02d}",
    )


def unavailable_remote_monitoring_snapshot() -> RemoteMonitoringSnapshot:
    return RemoteMonitoringSnapshot(
        cpu_percent=None,
        memory_used_gb=None,
        memory_total_gb=None,
        disk_used_gb=None,
        disk_total_gb=None,
        net_up_mbps=None,
        net_down_mbps=None,
        connection_count=None,
        process_count=None,
        load_average=None,
        observed=False,
    )


def default_remote_file_entries(remote_path: str) -> list[RemoteFileEntry]:
    if normalise_remote_path(remote_path) == "/":
        return [
            RemoteFileEntry("apps", "dir", 0, "2026-06-06"),
            RemoteFileEntry("logs", "dir", 0, "2026-06-06"),
            RemoteFileEntry("releases", "dir", 0, "2026-06-06"),
            RemoteFileEntry(".bash_history", "file", 2, "2026-06-05"),
            RemoteFileEntry(".profile", "file", 1, "2026-06-05"),
            RemoteFileEntry("README.txt", "file", 3, "2026-06-04"),
        ]
    return [
        RemoteFileEntry("current", "dir", 0, "2026-06-06"),
        RemoteFileEntry("archive", "dir", 0, "2026-06-05"),
        RemoteFileEntry("app.log", "file", 64, "2026-06-06"),
        RemoteFileEntry("health.json", "file", 4, "2026-06-06"),
    ]


def terminal_directory_path(uri: str, host: str) -> str | None:
    """Accept only a same-host OSC 7 file URI that denotes one literal SFTP path."""
    match = re.fullmatch(r"file://([a-zA-Z0-9._-]+|\[[a-fA-F0-9:]+\])(/[^\s?#]*)", uri, re.ASCII)
    authority = f"[{host}]" if ":" in host and not host.startswith("[") else host
    if not match or match[1].lower() != authority.lower():
        return None
    encoded = match[2]
    if re.search(r"%(?![0-9a-fA-F]{2})|%2[fF]", encoded):
        return None
    try:
        path = unquote(encoded, errors="strict")
    except UnicodeDecodeError:
        return None
    # Glob, quoting and escape metacharacters have meaning in the OpenSSH SFTP
    # batch interpreter. The shell report only enables literal directory listings.
    if not path.isprintable() or any(char in path for char in "\\\"'*?[]\ufffd") or "//" in path:
        return None
    if any(part in {".", ".."} for part in path.split("/")):
        return None
    return path.rstrip("/") or "/"


def normalise_remote_path(path: str | None) -> str:
    raw = safe.path_arg(path or "/", "remote path")
    if raw.startswith("-"):
        raise ValueError("remote path must not start with '-'")
    normalized = PurePosixPath(raw)
    if not normalized.is_absolute():
        normalized = PurePosixPath("/") / normalized
    return normalized.as_posix()


def parse_pair_mb(value: str) -> tuple[int, int]:
    left, separator, right = value.partition("/")
    if not separator:
        return 0, 0
    return clamp_int(left, 0, 10_000_000), clamp_int(right, 0, 10_000_000)


def _optional_pair_gb(value: str | None) -> tuple[float | None, float | None]:
    if value is None or "/" not in value:
        return None, None
    used_mb, total_mb = parse_pair_mb(value)
    return round(used_mb / 1024, 2), round(total_mb / 1024, 2)


def _format_monitoring_gb(value: float) -> str:
    # Keep small values readable while retaining useful precision on live
    # machines with larger memory and disk totals.
    if abs(value) < 1 or abs(value - round(value, 1)) < 1e-9:
        return f"{value:.1f}"
    return f"{value:.2f}"


def _parse_filesystem_usage(value: str | None) -> tuple[tuple[str, int], ...]:
    if not value or value == "-":
        return ()
    entries: list[tuple[str, int]] = []
    for item in value.split("|"):
        mount, separator, usage = item.rpartition(":")
        if not separator or not mount.startswith("/"):
            continue
        parsed_usage = _optional_clamp_int(usage.rstrip("%"), 0, 100)
        if parsed_usage is None:
            continue
        entries.append((mount, parsed_usage))
    return tuple(entries[:8])


def _optional_clamp_int(value: str | None, lower: int, upper: int) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(float(value))
    except ValueError:
        return None
    return max(lower, min(upper, parsed))


def _optional_float(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def clamp_int(value: str | None, lower: int, upper: int) -> int:
    try:
        parsed = int(float(value or "0"))
    except ValueError:
        return lower
    return max(lower, min(upper, parsed))


def checkmark(enabled: bool) -> str:
    return "yes" if enabled else "no"


def bool_status(enabled: bool) -> str:
    return "ok" if enabled else "disabled"


def _require_ssh_browser_profile(profile: Profile) -> None:
    if profile.protocol.lower() not in {"ssh", "sftp"}:
        raise ValueError(f"Moba connected-session workspace requires an SSH/SFTP profile: {profile.name}")
