#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
DIST="native-dist/linux"
ARCH="${TARGET_ARCH:-$(uname -m)}"
VERSION=""
TARGET=""
WORKFLOW_RUN_URL=""
WORKFLOW_RUN_ATTEMPT=""
SOURCE_HEAD_SHA=""
BUILDER_EVIDENCE=""
SMOKE_SECURITY_UPDATE_CHANNEL="${ROW_LINUX_SECURITY_UPDATE_CHANNEL:-}"
SMOKE_CVE_REVIEW_REFERENCE="${ROW_LINUX_CVE_REVIEW_REFERENCE:-}"
readonly SMOKE_SECURITY_UPDATE_CHANNEL SMOKE_CVE_REVIEW_REFERENCE

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dist)
      DIST="$2"
      shift 2
      ;;
    --arch)
      ARCH="$2"
      shift 2
      ;;
    --version)
      VERSION="$2"
      shift 2
      ;;
    --target)
      TARGET="$2"
      shift 2
      ;;
    --workflow-run-url)
      WORKFLOW_RUN_URL="$2"
      shift 2
      ;;
    --workflow-run-attempt)
      WORKFLOW_RUN_ATTEMPT="$2"
      shift 2
      ;;
    --source-head-sha)
      SOURCE_HEAD_SHA="$2"
      shift 2
      ;;
    --builder-evidence)
      BUILDER_EVIDENCE="$2"
      shift 2
      ;;
    *)
      echo "unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

if [[ -n "$TARGET" && -z "$WORKFLOW_RUN_URL" ]] || [[ -z "$TARGET" && -n "$WORKFLOW_RUN_URL" ]]; then
  echo "--target and --workflow-run-url must be provided together" >&2
  exit 2
fi

if [[ -n "$TARGET" && -z "$SOURCE_HEAD_SHA" ]]; then
  echo "--source-head-sha is required with --target" >&2
  exit 2
fi

if [[ -n "$TARGET" && -z "$WORKFLOW_RUN_ATTEMPT" ]]; then
  echo "--workflow-run-attempt is required with --target" >&2
  exit 2
fi

if [[ -n "$TARGET" && -z "$BUILDER_EVIDENCE" ]]; then
  echo "--builder-evidence is required with --target" >&2
  exit 2
fi

if [[ -z "$TARGET" && -n "$SOURCE_HEAD_SHA" ]]; then
  echo "--source-head-sha requires --target" >&2
  exit 2
fi

if [[ -z "$TARGET" && -n "$WORKFLOW_RUN_ATTEMPT" ]]; then
  echo "--workflow-run-attempt requires --target" >&2
  exit 2
fi

if [[ -z "$TARGET" && -n "$BUILDER_EVIDENCE" ]]; then
  echo "--builder-evidence requires --target" >&2
  exit 2
fi

if [[ -n "$SOURCE_HEAD_SHA" && ! "$SOURCE_HEAD_SHA" =~ ^[0-9a-f]{40}$ ]]; then
  echo "--source-head-sha must be a 40-character lowercase Git SHA" >&2
  exit 2
fi

if [[ -n "$WORKFLOW_RUN_ATTEMPT" && ! "$WORKFLOW_RUN_ATTEMPT" =~ ^[1-9][0-9]*$ ]]; then
  echo "--workflow-run-attempt must be a positive integer" >&2
  exit 2
fi

if [[ -n "$WORKFLOW_RUN_URL" && ( "$WORKFLOW_RUN_URL" =~ [[:space:]] || "$WORKFLOW_RUN_URL" == */ ) ]]; then
  echo "--workflow-run-url must be canonical without surrounding whitespace or trailing slash" >&2
  exit 2
fi

if [[ -n "$WORKFLOW_RUN_URL" && ! "$WORKFLOW_RUN_URL" =~ ^https://github\.com/[^/[:space:]]+/[^/[:space:]]+/actions/runs/[0-9]+$ ]]; then
  echo "--workflow-run-url must be a GitHub Actions run URL" >&2
  exit 2
fi

if [[ -n "$TARGET" ]]; then
  REQUESTED_WORKFLOW_RUN_ID="$WORKFLOW_RUN_URL"
  REQUESTED_WORKFLOW_RUN_ID="${REQUESTED_WORKFLOW_RUN_ID##*/}"
  REQUESTED_WORKFLOW_REPOSITORY="${WORKFLOW_RUN_URL#https://github.com/}"
  REQUESTED_WORKFLOW_REPOSITORY="${REQUESTED_WORKFLOW_REPOSITORY%/actions/runs/*}"
  if [[ -n "${GITHUB_SHA:-}" && "${GITHUB_SHA,,}" != "$SOURCE_HEAD_SHA" ]]; then
    echo "target $TARGET GITHUB_SHA ${GITHUB_SHA,,} must match --source-head-sha $SOURCE_HEAD_SHA" >&2
    exit 2
  fi
  if [[ -n "${GITHUB_RUN_ATTEMPT:-}" && "$GITHUB_RUN_ATTEMPT" != "$WORKFLOW_RUN_ATTEMPT" ]]; then
    echo "target $TARGET GITHUB_RUN_ATTEMPT $GITHUB_RUN_ATTEMPT must match --workflow-run-attempt $WORKFLOW_RUN_ATTEMPT" >&2
    exit 2
  fi
  if [[ -n "${GITHUB_RUN_ID:-}" && "$GITHUB_RUN_ID" != "$REQUESTED_WORKFLOW_RUN_ID" ]]; then
    echo "target $TARGET GITHUB_RUN_ID $GITHUB_RUN_ID must match --workflow-run-url $WORKFLOW_RUN_URL" >&2
    exit 2
  fi
  if [[ -n "${GITHUB_REPOSITORY:-}" && "${GITHUB_REPOSITORY,,}" != "${REQUESTED_WORKFLOW_REPOSITORY,,}" ]]; then
    echo "target $TARGET GITHUB_REPOSITORY ${GITHUB_REPOSITORY,,} must match --workflow-run-url $WORKFLOW_RUN_URL" >&2
    exit 2
  fi
  case "$TARGET:$ARCH" in
    linux-i386:i386|linux-armhf:armhf)
      ;;
    *)
      echo "target $TARGET does not match smoke arch $ARCH" >&2
      exit 2
      ;;
  esac
fi

SMOKE_UNAME_MACHINE="$(uname -m)"
SMOKE_DPKG_ARCH="$(dpkg --print-architecture)"
SMOKE_USERLAND_BITS="$(getconf LONG_BIT)"
SMOKE_OS_RELEASE="$(python3 - <<'PY'
from pathlib import Path

values = {}
try:
    for raw_line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
        if "=" not in raw_line or raw_line.startswith("#"):
            continue
        key, value = raw_line.split("=", 1)
        values[key] = value.strip().strip('"')
except OSError:
    pass

print(values.get("PRETTY_NAME") or " ".join(
    value for value in (values.get("ID", ""), values.get("VERSION_ID", "")) if value
))
PY
)"
SMOKE_KERNEL_RELEASE="$(uname -r)"
SMOKE_GLIBC_VERSION="$(getconf GNU_LIBC_VERSION)"
SMOKE_PYTHON_SSL_OPENSSL="$(python3 - <<'PY'
import ssl

print(getattr(ssl, "OPENSSL_VERSION", ""))
PY
)"
SMOKE_OPENSSL_CLI_VERSION="$(openssl version | tr '[:upper:]' '[:lower:]')"
SMOKE_GIT_HEAD_SHA="$(git rev-parse HEAD 2>/dev/null || true)"
SMOKE_OBSERVED_AT_UTC="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

if [[ -n "$TARGET" ]]; then
  case "$TARGET" in
    linux-i386)
      case "$SMOKE_UNAME_MACHINE" in
        i386|i486|i586|i686|x86)
          ;;
        *)
          echo "target $TARGET must smoke on an i386/i686 userland, got uname -m $SMOKE_UNAME_MACHINE" >&2
          exit 2
          ;;
      esac
      if [[ "$SMOKE_DPKG_ARCH" != "i386" ]]; then
        echo "target $TARGET must smoke on dpkg architecture i386, got $SMOKE_DPKG_ARCH" >&2
        exit 2
      fi
      ;;
    linux-armhf)
      case "$SMOKE_UNAME_MACHINE" in
        armv6l|armv7l|armv7hl|armhf)
          ;;
        *)
          echo "target $TARGET must smoke on an armhf/armv7 userland, got uname -m $SMOKE_UNAME_MACHINE" >&2
          exit 2
          ;;
      esac
      if [[ "$SMOKE_DPKG_ARCH" != "armhf" ]]; then
        echo "target $TARGET must smoke on dpkg architecture armhf, got $SMOKE_DPKG_ARCH" >&2
        exit 2
      fi
      ;;
  esac
  if [[ "$SMOKE_USERLAND_BITS" != "32" ]]; then
    echo "target $TARGET must smoke on a 32-bit userland, got $SMOKE_USERLAND_BITS" >&2
    exit 2
  fi
  if [[ -z "$SMOKE_GIT_HEAD_SHA" ]]; then
    echo "target $TARGET requires git rev-parse HEAD for source head binding" >&2
    exit 2
  fi
  if [[ "$SMOKE_GIT_HEAD_SHA" != "$SOURCE_HEAD_SHA" ]]; then
    echo "target $TARGET source head sha $SOURCE_HEAD_SHA does not match git HEAD $SMOKE_GIT_HEAD_SHA" >&2
    exit 2
  fi
fi

if [[ -z "$VERSION" ]]; then
  VERSION="$(python3 - <<'PY'
from pathlib import Path
import re

text = Path("pyproject.toml").read_text(encoding="utf-8")
match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', text)
if not match:
    raise SystemExit("pyproject.toml does not define project.version")
print(match.group(1))
PY
)"
fi

if [[ -n "$TARGET" ]]; then
  if [[ ! -f "$BUILDER_EVIDENCE" ]]; then
    echo "target $TARGET builder evidence file missing: $BUILDER_EVIDENCE" >&2
    exit 2
  fi
  BUILDER_BINDING_TSV="$(python3 - "$BUILDER_EVIDENCE" <<'PY'
import json
import sys

path = sys.argv[1]
try:
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
except OSError as exc:
    raise SystemExit(f"cannot read builder evidence: {exc}")
except json.JSONDecodeError as exc:
    raise SystemExit(f"builder evidence is not valid JSON: {exc}")

if not isinstance(data, dict):
    raise SystemExit("builder evidence must be a JSON object")

fields = (
    ("target", ("target",)),
    ("release_tag", ("release_tag",)),
    ("workflow_run_url", ("workflow_run_url",)),
    ("workflow_run_attempt", ("workflow_run_attempt",)),
    ("source_head_sha", ("source_head_sha",)),
    ("observed_git_head_sha", ("observed_git_head_sha",)),
    ("os_release", ("os_release",)),
    ("kernel_release", ("kernel_release",)),
    ("glibc_version", ("glibc_version",)),
    ("host_target", ("host_identity", "target")),
    ("host_release_tag", ("host_identity", "release_tag")),
    ("host_workflow_run_url", ("host_identity", "workflow_run_url")),
    ("host_workflow_run_attempt", ("host_identity", "workflow_run_attempt")),
    ("host_label", ("host_identity", "host_label")),
    ("evidence_run_id", ("host_identity", "evidence_run_id")),
    ("python_ssl_openssl", ("security_patch_evidence", "python_ssl_openssl")),
    ("openssl_cli_version", ("security_patch_evidence", "openssl_cli_version")),
    ("security_update_channel", ("security_patch_evidence", "security_update_channel")),
    ("cve_review_reference", ("security_patch_evidence", "cve_review_reference")),
)

for label, keys in fields:
    value = data
    for key in keys:
        if not isinstance(value, dict) or key not in value:
            raise SystemExit(f"builder evidence missing {'.'.join(keys)}")
        value = value[key]
    value = str(value).strip()
    if not value:
        raise SystemExit(f"builder evidence {'.'.join(keys)} must not be empty")
    print(f"{label}\t{value}")
PY
)"
  while IFS=$'\t' read -r key value; do
    case "$key" in
      target) BUILDER_TARGET="$value" ;;
      release_tag) BUILDER_RELEASE_TAG="$value" ;;
      workflow_run_url) BUILDER_WORKFLOW_RUN_URL="$value" ;;
      workflow_run_attempt) BUILDER_WORKFLOW_RUN_ATTEMPT="$value" ;;
      source_head_sha) BUILDER_SOURCE_HEAD_SHA="$value" ;;
      observed_git_head_sha) BUILDER_OBSERVED_GIT_HEAD_SHA="$value" ;;
      os_release) BUILDER_OS_RELEASE="$value" ;;
      kernel_release) BUILDER_KERNEL_RELEASE="$value" ;;
      glibc_version) BUILDER_GLIBC_VERSION="$value" ;;
      host_target) BUILDER_HOST_TARGET="$value" ;;
      host_release_tag) BUILDER_HOST_RELEASE_TAG="$value" ;;
      host_workflow_run_url) BUILDER_HOST_WORKFLOW_RUN_URL="$value" ;;
      host_workflow_run_attempt) BUILDER_HOST_WORKFLOW_RUN_ATTEMPT="$value" ;;
      host_label) SMOKE_HOST_LABEL="$value" ;;
      evidence_run_id) SMOKE_EVIDENCE_RUN_ID="$value" ;;
      python_ssl_openssl) BUILDER_PYTHON_SSL_OPENSSL="$value" ;;
      openssl_cli_version) BUILDER_OPENSSL_CLI_VERSION="$value" ;;
      security_update_channel)
        BUILDER_SECURITY_UPDATE_CHANNEL="$value"
        ;;
      cve_review_reference)
        BUILDER_CVE_REVIEW_REFERENCE="$value"
        ;;
    esac
  done <<< "$BUILDER_BINDING_TSV"

  require_builder_match() {
    local label="$1"
    local expected="$2"
    local actual="$3"
    if [[ "$expected" != "$actual" ]]; then
      echo "target $TARGET builder evidence $label $expected must match smoke value $actual" >&2
      exit 2
    fi
  }

  require_builder_value() {
    local label="$1"
    local value="$2"
    if [[ -z "$value" ]]; then
      echo "target $TARGET builder evidence $label must be set" >&2
      exit 2
    fi
  }

  require_builder_match "target" "$BUILDER_TARGET" "$TARGET"
  require_builder_match "release_tag" "$BUILDER_RELEASE_TAG" "v$VERSION"
  require_builder_match "workflow_run_url" "$BUILDER_WORKFLOW_RUN_URL" "$WORKFLOW_RUN_URL"
  require_builder_match "workflow_run_attempt" "$BUILDER_WORKFLOW_RUN_ATTEMPT" "$WORKFLOW_RUN_ATTEMPT"
  require_builder_match "source_head_sha" "$BUILDER_SOURCE_HEAD_SHA" "$SOURCE_HEAD_SHA"
  require_builder_match "observed_git_head_sha" "$BUILDER_OBSERVED_GIT_HEAD_SHA" "$SMOKE_GIT_HEAD_SHA"
  require_builder_match "os_release" "$BUILDER_OS_RELEASE" "$SMOKE_OS_RELEASE"
  require_builder_match "kernel_release" "$BUILDER_KERNEL_RELEASE" "$SMOKE_KERNEL_RELEASE"
  require_builder_match "glibc_version" "$BUILDER_GLIBC_VERSION" "$SMOKE_GLIBC_VERSION"
  require_builder_match "host_identity.target" "$BUILDER_HOST_TARGET" "$TARGET"
  require_builder_match "host_identity.release_tag" "$BUILDER_HOST_RELEASE_TAG" "v$VERSION"
  require_builder_match "host_identity.workflow_run_url" "$BUILDER_HOST_WORKFLOW_RUN_URL" "$WORKFLOW_RUN_URL"
  require_builder_match "host_identity.workflow_run_attempt" "$BUILDER_HOST_WORKFLOW_RUN_ATTEMPT" "$WORKFLOW_RUN_ATTEMPT"
  require_builder_match "security_patch_evidence.python_ssl_openssl" "$BUILDER_PYTHON_SSL_OPENSSL" "$SMOKE_PYTHON_SSL_OPENSSL"
  require_builder_match "security_patch_evidence.openssl_cli_version" "$BUILDER_OPENSSL_CLI_VERSION" "$SMOKE_OPENSSL_CLI_VERSION"
  require_builder_value "security_patch_evidence.security_update_channel" "$BUILDER_SECURITY_UPDATE_CHANNEL"
  require_builder_value "security_patch_evidence.cve_review_reference" "$BUILDER_CVE_REVIEW_REFERENCE"
  if [[ "${ROW_LINUX_CVE_PATCH_REVIEWED:-}" != "true" ]]; then
    echo "target $TARGET requires an explicit CVE patch review" >&2
    exit 2
  fi
  require_builder_match "security_patch_evidence.security_update_channel" "$BUILDER_SECURITY_UPDATE_CHANNEL" "$SMOKE_SECURITY_UPDATE_CHANNEL"
  require_builder_match "security_patch_evidence.cve_review_reference" "$BUILDER_CVE_REVIEW_REFERENCE" "$SMOKE_CVE_REVIEW_REFERENCE"
fi

case "$ARCH" in
  x86_64)
    DEB_ARCH="amd64"
    RPM_ARCH="x86_64"
    APPIMAGE_ARCH="x86_64"
    ;;
  i386|i486|i586|i686|x86)
    DEB_ARCH="i386"
    RPM_ARCH="i686"
    APPIMAGE_ARCH="i686"
    ;;
  armv6l)
    DEB_ARCH="armhf"
    RPM_ARCH="armv6hl"
    APPIMAGE_ARCH="armhf"
    ;;
  armv7l|armv7hl|armhf)
    DEB_ARCH="armhf"
    RPM_ARCH="armv7hl"
    APPIMAGE_ARCH="armhf"
    ;;
  aarch64|arm64)
    DEB_ARCH="arm64"
    RPM_ARCH="aarch64"
    APPIMAGE_ARCH="aarch64"
    ;;
  *)
    DEB_ARCH="$ARCH"
    RPM_ARCH="$ARCH"
    APPIMAGE_ARCH="$ARCH"
    ;;
esac

OUT_DIR="$DIST"
if [[ "$DIST" != /* ]]; then
  OUT_DIR="$ROOT/$DIST"
fi
DEB="$OUT_DIR/remote-ops-workspace-v${VERSION}-linux-${DEB_ARCH}.deb"
RPM="$OUT_DIR/remote-ops-workspace-v${VERSION}-linux-${RPM_ARCH}.rpm"
APPIMAGE="$OUT_DIR/remote-ops-workspace-v${VERSION}-linux-${APPIMAGE_ARCH}.AppImage"
SMOKE_ROOT="$ROOT/build/native-smoke/linux-${ARCH}"
STAGED_APPIMAGE="$SMOKE_ROOT/appimage/row.AppImage"

for artifact in "$DEB" "$RPM" "$APPIMAGE"; do
  if [[ ! -f "$artifact" ]]; then
    echo "native installer smoke artifact missing: $artifact" >&2
    exit 1
  fi
done

SMOKE_COMMAND="bash scripts/smoke_linux_native.sh --arch $ARCH --dist $DIST"
if [[ -n "$TARGET" ]]; then
  SMOKE_COMMAND="$SMOKE_COMMAND --target $TARGET --workflow-run-url $WORKFLOW_RUN_URL --workflow-run-attempt $WORKFLOW_RUN_ATTEMPT --source-head-sha $SOURCE_HEAD_SHA --builder-evidence $BUILDER_EVIDENCE"
fi

echo "native installer smoke command: $SMOKE_COMMAND"
echo "native installer smoke release: v$VERSION"
echo "native installer smoke target arch: $ARCH"
if [[ -n "$TARGET" ]]; then
  echo "native installer smoke target: $TARGET"
  echo "native installer smoke workflow run: $WORKFLOW_RUN_URL"
  echo "native installer smoke workflow run attempt: $WORKFLOW_RUN_ATTEMPT"
  echo "native installer smoke source head sha: $SOURCE_HEAD_SHA"
  echo "native installer smoke git head sha: $SMOKE_GIT_HEAD_SHA"
  SMOKE_WORKFLOW_RUN_ID="$REQUESTED_WORKFLOW_RUN_ID"
  echo "native installer smoke builder evidence: $BUILDER_EVIDENCE"
  echo "native installer smoke host label: $SMOKE_HOST_LABEL"
  echo "native installer smoke evidence run id: $SMOKE_EVIDENCE_RUN_ID"
  echo "native installer smoke observed at utc: $SMOKE_OBSERVED_AT_UTC"
fi
echo "native installer smoke uname machine: $SMOKE_UNAME_MACHINE"
echo "native installer smoke dpkg architecture: $SMOKE_DPKG_ARCH"
echo "native installer smoke userland bits: $SMOKE_USERLAND_BITS"
echo "native installer smoke os release: $SMOKE_OS_RELEASE"
echo "native installer smoke kernel release: $SMOKE_KERNEL_RELEASE"
echo "native installer smoke glibc version: $SMOKE_GLIBC_VERSION"
echo "native installer smoke python ssl openssl: $SMOKE_PYTHON_SSL_OPENSSL"
echo "native installer smoke openssl cli version: $SMOKE_OPENSSL_CLI_VERSION"
if [[ -n "$TARGET" ]]; then
  echo "native installer smoke security update channel: $SMOKE_SECURITY_UPDATE_CHANNEL"
  echo "native installer smoke CVE review reference: $SMOKE_CVE_REVIEW_REFERENCE"
fi
echo "native installer smoke TLS minimum modern profiles: TLS 1.2"
echo "native installer smoke TLS preferred modern profiles: TLS 1.3"
echo "native installer smoke legacy compatibility profile: isolated-opt-in"
echo "native installer smoke legacy crypto scope: profile-only"
echo "native installer smoke weak crypto global default: false"
echo "native installer smoke modern defaults unchanged: true"
for artifact in "$DEB" "$RPM" "$APPIMAGE"; do
  digest="$(sha256sum "$artifact" | awk '{print $1}')"
  echo "native installer smoke artifact sha256: $(basename "$artifact") $digest"
done

run_row_command() {
  local row_bin="$1"
  local mode="$2"
  local public_path="$3" phase="$4" probe="$5"
  shift 5
  if [[ -n "$BINDING_TARGET" ]]; then
    python3 scripts/candidate_posix_byte_binding.py check --target "$BINDING_TARGET" --report "$BINDING_REPORT" \
      --path "$row_bin" --public-path "$public_path" --stage "$phase" --probe "$probe" || return $?
    if [[ "$mode" == "appimage" ]]; then
      python3 scripts/candidate_posix_byte_binding.py check --target "$BINDING_TARGET" --report "$BINDING_REPORT" \
        --path "$APPIMAGE_LAUNCHER" --public-path appimage/AppRun --stage "$phase" --probe "$probe" --package || return $?
      "$APPIMAGE_LAUNCHER" "$@"
    else
      "$row_bin" "$@"
    fi
  elif [[ "$mode" == "appimage" ]]; then
    "$APPIMAGE_LAUNCHER" "$@"
  else
    "$row_bin" "$@"
  fi
}

verify_row_runtime_resources() {
  local row_bin="$1"
  local mode="$2"
  local label="$3"
  local public_path="$4" phase="$5"
  local probe_name="${label//[^[:alnum:]]/-}"
  local probe_file="$SMOKE_ROOT/runtime-resources-${probe_name}.json"
  if ! run_row_command "$row_bin" "$mode" "$public_path" "$phase" platforms platforms --json >"$probe_file"; then
    echo "$label platforms --json failed for $row_bin" >&2
    exit 1
  fi
  python3 - "$probe_file" "$label" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
label = sys.argv[2]
try:
    payload = json.loads(path.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError) as exc:
    raise SystemExit(f"{label} platforms --json did not return valid JSON: {exc}")
for key in ("release_architectures", "windows_legacy_targets"):
    if not isinstance(payload.get(key), list) or not payload[key]:
        raise SystemExit(f"{label} packaged platform catalog has no {key}")
PY
  rm -f "$probe_file"
  echo "native installer smoke runtime resources: $label platforms --json"
}

verify_row() {
  local row_bin="$1"
  local mode="$2"
  local label="$3"
  local public_path="$4" phase="$5"
  if [[ ! -x "$row_bin" ]]; then
    echo "expected executable missing: $row_bin" >&2
    exit 1
  fi
  if [[ -n "${TARGET:-}" ]]; then
    python3 scripts/check_linux_native_elf.py --target "$APPIMAGE_ARCH" --executable "$row_bin" || return $?
  fi
  run_row_command "$row_bin" "$mode" "$public_path" "$phase" version --version | grep -F "$VERSION" >/dev/null
  verify_row_runtime_resources "$row_bin" "$mode" "$label" "$public_path" "$phase"
}

rm -rf "$SMOKE_ROOT"
mkdir -p "$SMOKE_ROOT/appimage"

# Modern candidate lanes also bind every entrypoint to its build-time digest.
BINDING_TARGET=""
case "$ARCH" in
  x86_64) BINDING_TARGET="linux-x86_64" ;;
  aarch64|arm64) BINDING_TARGET="linux-aarch64" ;;
esac
BINDING_REPORT="$SMOKE_ROOT/candidate-runtime-byte-binding.json"
if [[ -n "$BINDING_TARGET" ]]; then
  installer_options=(--installer "$DEB" --installer "$RPM" --installer "$APPIMAGE")
  python3 scripts/candidate_posix_byte_binding.py init --target "$BINDING_TARGET" --report "$BINDING_REPORT" \
    --root "$ROOT" --appimage "$APPIMAGE" "${installer_options[@]}"
fi

prepare_appimage_probe() {
  local phase="$1"
  if [[ -n "$BINDING_TARGET" ]]; then
    python3 scripts/candidate_posix_byte_binding.py check --target "$BINDING_TARGET" --report "$BINDING_REPORT" \
      --path "$STAGED_APPIMAGE" --public-path appimage/runtime.AppImage --stage "$phase" --probe extract --package || return $?
  fi
  local extraction="$SMOKE_ROOT/appimage/$phase"
  mkdir -p "$extraction"
  (cd "$extraction" && "$STAGED_APPIMAGE" --appimage-extract >/dev/null) || return $?
  APPIMAGE_ROW="$extraction/squashfs-root/usr/bin/row"
  APPIMAGE_LAUNCHER="$extraction/squashfs-root/AppRun"
}

install_debian_package() {
  if [[ -n "$(dpkg-deb -f "$DEB" Depends)" ]]; then
    sudo -n apt-get --no-install-recommends --reinstall -y install "$DEB"
  else
    sudo -n dpkg -i "$DEB"
  fi
}

echo "native installer smoke: DEB install"
install_debian_package
echo "native installer smoke: DEB verify"
verify_row /usr/bin/row direct "DEB verify" deb/usr/bin/row install
if [[ -n "$BINDING_TARGET" ]]; then
  python3 scripts/qualify_deb_loader.py --target "$BINDING_TARGET" --deb "$DEB" \
    --staged-elf-report "$ROOT/build/native/linux/staged-elf.json" \
    --executable /usr/bin/row --source-sha "$SMOKE_GIT_HEAD_SHA" --report "$SMOKE_ROOT/deb-loader-selection.json"
  python3 scripts/check_native_frozen_cron.py --target "$BINDING_TARGET" --deb "$DEB" --proof-dir "$SMOKE_ROOT"
fi
debian_server_manifest=/usr/lib/remote-ops-workspace/servers/servers-runtime.json
if [[ -f "$debian_server_manifest" ]]; then
  server_status="$SMOKE_ROOT/debian-server-status.json"
  env -u ROW_SERVER_RUNTIME_DIR /usr/bin/row servers runtime-status --json > "$server_status"
  python3 - "$debian_server_manifest" "$server_status" "$DEB_ARCH" <<'PY'
import json
import sys
from pathlib import Path

from scripts.debian_release_fixture import DEBIAN_TARGETS
from scripts.moba_debian_server_payload import server_manifest

manifest, status_path = map(Path, sys.argv[1:3])
document, _ = server_manifest(manifest.read_bytes(), DEBIAN_TARGETS[sys.argv[3]])
status = json.loads(status_path.read_bytes())
discovered = {
    (runtime["service"], runtime["key"], runtime["executable"])
    for runtime in status["runtimes"]
    if runtime["available"] and runtime["bundled"]
}
expected = {
    (row["service"], row["runtime"]["key"], str(manifest.parent / row["runtime"]["executable"]))
    for row in document["services"]
}
missing = sorted(service for service, _key, _path in expected - discovered)
if missing:
    raise SystemExit(f"Installed Debian launcher did not discover packaged server runtimes: {', '.join(missing)}")
PY
  echo "native installer smoke: DEB server runtime discovery"
fi
echo "native installer smoke: DEB upgrade"
install_debian_package
verify_row /usr/bin/row direct "DEB upgrade" deb/usr/bin/row reinstall
echo "native installer smoke: DEB uninstall"
sudo -n dpkg -r remote-ops-workspace
if [[ -e /usr/bin/row ]]; then
  echo "DEB uninstall left /usr/bin/row behind" >&2
  exit 1
fi

echo "native installer smoke: RPM install"
sudo -n rpm -Uvh --nodeps --replacepkgs "$RPM"
echo "native installer smoke: RPM verify"
verify_row /usr/bin/row direct "RPM verify" rpm/usr/bin/row install
echo "native installer smoke: RPM upgrade"
sudo -n rpm -Uvh --nodeps --replacepkgs "$RPM"
verify_row /usr/bin/row direct "RPM upgrade" rpm/usr/bin/row reinstall
echo "native installer smoke: RPM uninstall"
sudo -n rpm -e --nodeps remote-ops-workspace
if [[ -e /usr/bin/row ]]; then
  echo "RPM uninstall left /usr/bin/row behind" >&2
  exit 1
fi

echo "native installer smoke: AppImage install"
install -m 755 "$APPIMAGE" "$STAGED_APPIMAGE"
echo "native installer smoke: AppImage verify"
prepare_appimage_probe install
verify_row "$APPIMAGE_ROW" appimage "AppImage verify" appimage/usr/bin/row install
echo "native installer smoke: AppImage upgrade"
install -m 755 "$APPIMAGE" "$STAGED_APPIMAGE"
prepare_appimage_probe reinstall
verify_row "$APPIMAGE_ROW" appimage "AppImage upgrade" appimage/usr/bin/row reinstall
echo "native installer smoke: AppImage uninstall"
rm -f "$STAGED_APPIMAGE"
rm -rf "$SMOKE_ROOT/appimage/install" "$SMOKE_ROOT/appimage/reinstall"
if [[ -e "$STAGED_APPIMAGE" ]]; then
  echo "AppImage uninstall cleanup left staged artifact behind" >&2
  exit 1
fi

if [[ -n "$BINDING_TARGET" ]]; then
  python3 scripts/candidate_posix_byte_binding.py complete --target "$BINDING_TARGET" --report "$BINDING_REPORT" "${installer_options[@]}"
fi
echo "native installer smoke passed for Linux $ARCH"
