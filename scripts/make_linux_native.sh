#!/usr/bin/env bash
set -euo pipefail
# Release files have the same public modes even when capture keeps evidence private.
umask 022

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PYTHON_BIN="${PYTHON_BIN:-python3}"
DIST="${DIST:-native-dist/linux}"
VERSION="$("$PYTHON_BIN" - <<'PY'
from pathlib import Path
import re

text = Path("pyproject.toml").read_text(encoding="utf-8")
match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', text)
if not match:
    raise SystemExit("pyproject.toml does not define project.version")
print(match.group(1))
PY
)"

EXPECTED_TAG="v${VERSION}"
if [[ -n "${RELEASE_TAG:-}" && "${RELEASE_TAG}" != "${EXPECTED_TAG}" ]]; then
  echo "RELEASE_TAG='${RELEASE_TAG}' does not match project version ${EXPECTED_TAG}" >&2
  exit 1
fi
if [[ "${GITHUB_REF_TYPE:-}" == "tag" && "${GITHUB_REF_NAME:-}" != "${EXPECTED_TAG}" ]]; then
  echo "GITHUB_REF_NAME='${GITHUB_REF_NAME:-}' does not match project version ${EXPECTED_TAG}" >&2
  exit 1
fi
if [[ -n "${GITHUB_REF_NAME:-}" && "${GITHUB_REF_NAME}" == v* && "${GITHUB_REF_NAME}" != "${EXPECTED_TAG}" ]]; then
  echo "GITHUB_REF_NAME='${GITHUB_REF_NAME}' does not match project version ${EXPECTED_TAG}" >&2
  exit 1
fi

SOURCE_DATE_EPOCH="$("$PYTHON_BIN" -c 'from scripts.make_release import source_date_epoch; print(source_date_epoch())')"
export SOURCE_DATE_EPOCH

HOST_ARCH="$(uname -m)"
UNAME_ARCH="${TARGET_ARCH:-$HOST_ARCH}"
case "$UNAME_ARCH" in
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
    DEB_ARCH="$UNAME_ARCH"
    RPM_ARCH="$UNAME_ARCH"
    APPIMAGE_ARCH="$UNAME_ARCH"
    ;;
esac

case "$DIST" in
  /*) OUT_DIR="$DIST" ;;
  *) OUT_DIR="$ROOT/$DIST" ;;
esac
BUILD_DIR="$ROOT/build/native/linux"
PY_DIST="$BUILD_DIR/pyinstaller-dist"
PY_WORK="$BUILD_DIR/pyinstaller-work"
LAUNCHER="$BUILD_DIR/row_launcher.py"

if ! command -v file >/dev/null; then
  echo "Linux native packaging requires the file utility for appimagetool" >&2
  exit 1
fi

rm -rf "$BUILD_DIR"
mkdir -p "$OUT_DIR" "$PY_DIST" "$PY_WORK"

cat > "$LAUNCHER" <<'PY'
from remote_ops_workspace.cli import main

raise SystemExit(main())
PY

"$PYTHON_BIN" -m PyInstaller.utils.cliutils.makespec \
  --onefile \
  --name row \
  --console \
  --specpath "$BUILD_DIR" \
  --collect-submodules remote_ops_workspace \
  --collect-data remote_ops_workspace \
  --add-data "$ROOT/configs:remote_ops_workspace/configs" \
  --add-data "$ROOT/apps/web:remote_ops_workspace/web" \
  --copy-metadata remote-ops-workspace \
  --collect-submodules pyftpdlib \
  --collect-submodules OpenSSL \
  --hidden-import asyncore \
  --hidden-import asynchat \
  "$LAUNCHER"
"$PYTHON_BIN" scripts/linux_frozen_runpaths.py "$BUILD_DIR/row.spec"
"$PYTHON_BIN" -m PyInstaller --clean --noconfirm --distpath "$PY_DIST" --workpath "$PY_WORK" "$BUILD_DIR/row.spec"

ROW_BIN="$PY_DIST/row"
if [[ ! -x "$ROW_BIN" ]]; then
  echo "PyInstaller did not create $ROW_BIN" >&2
  exit 1
fi
"$PYTHON_BIN" scripts/check_linux_native_elf.py --target "$APPIMAGE_ARCH" --executable "$ROW_BIN"
launcher_depends="$("$PYTHON_BIN" scripts/debian_native_dependencies.py "$ROW_BIN")"
minimum_glibc=""
glibc_dependency='(^|, )libc6 \(>= ([0-9]+(\.[0-9]+)+)\)(, |$)'
if [[ "$launcher_depends" =~ $glibc_dependency ]]; then
  minimum_glibc="${BASH_REMATCH[2]}"
fi

PKGROOT="$BUILD_DIR/pkgroot"
install -Dm755 "$ROW_BIN" "$PKGROOT/usr/bin/row"
install -Dm644 "$ROOT/LICENSE" "$PKGROOT/usr/share/doc/remote-ops-workspace/LICENSE"
install -Dm644 "$ROOT/NOTICE" "$PKGROOT/usr/share/doc/remote-ops-workspace/NOTICE"
install -Dm644 "$ROOT/redistribution-evidence/THIRD_PARTY_NOTICES.md" "$PKGROOT/usr/share/doc/remote-ops-workspace/THIRD_PARTY_NOTICES.md"
install -Dm644 "$ROOT/README.md" "$PKGROOT/usr/share/doc/remote-ops-workspace/README.md"
"$PYTHON_BIN" scripts/stage_linux_runtime_licenses.py "$PKGROOT/usr/share/doc/remote-ops-workspace/licenses"
if [[ -d "$BUILD_DIR/system-runtime-notices" ]]; then
  cp -a "$BUILD_DIR/system-runtime-notices/." "$PKGROOT/usr/share/doc/remote-ops-workspace/licenses/"
fi
cat > "$PKGROOT/usr/share/doc/remote-ops-workspace/RELEASE_TARGET.md" <<EOF
# Linux native release

Package: remote-ops-workspace
Version: v$VERSION
Target: Linux $UNAME_ARCH
Build host architecture: $HOST_ARCH

This native package installs the standalone row command built with
PyInstaller. Protocol sessions still depend on Linux system tools such as
OpenSSH, FreeRDP, TigerVNC, virt-viewer, x2goclient, mosh, and Xorg/Wayland
display tooling.

TARGET_ARCH may be used to select the artifact naming/mapping for a matching
builder, but this script does not cross-compile PyInstaller binaries. Run it on
the requested architecture or in an equivalent container/runner.
EOF
if [[ -n "$minimum_glibc" ]]; then
  printf '\nThe frozen row launcher requires glibc %s or newer. Check your host with\n`getconf GNU_LIBC_VERSION`.\n' \
    "$minimum_glibc" >> "$PKGROOT/usr/share/doc/remote-ops-workspace/RELEASE_TARGET.md"
fi

DEB_ROOT="$BUILD_DIR/debroot"
mkdir -p "$DEB_ROOT"
cp -a "$PKGROOT/." "$DEB_ROOT/"
mobapt_executables=()
server_extra_executables=()
xvfb_depends=""
if [[ -n "${ROW_RELEASE_XVFB_DEB:-}" || -n "${ROW_RELEASE_XVFB_SHA256:-}" ]]; then
  xvfb_depends="$("$PYTHON_BIN" scripts/stage_debian_xvfb.py \
    --xvfb-deb "${ROW_RELEASE_XVFB_DEB:?Set ROW_RELEASE_XVFB_DEB}" \
    --sha256 "${ROW_RELEASE_XVFB_SHA256:?Set ROW_RELEASE_XVFB_SHA256}" \
    --debian-root "$DEB_ROOT" --architecture "$DEB_ARCH")"
fi
if [[ -n "${ROW_RELEASE_MOBAPT_BUNDLE:-}" || -n "${ROW_RELEASE_MOBAPT_REVIEW_SHA256:-}" ]]; then
  mobapt_tools="$("$PYTHON_BIN" scripts/stage_debian_mobapt_cache.py \
    --bundle "${ROW_RELEASE_MOBAPT_BUNDLE:?Set ROW_RELEASE_MOBAPT_BUNDLE}" \
    --review-sha256 "${ROW_RELEASE_MOBAPT_REVIEW_SHA256:?Set ROW_RELEASE_MOBAPT_REVIEW_SHA256}" \
    --debian-root "$DEB_ROOT" --architecture "$DEB_ARCH")"
  mapfile -t mobapt_executables <<< "$mobapt_tools"
  for executable in "${mobapt_executables[@]}"; do
    server_extra_executables+=(--extra-executable "$executable")
  done
fi
if [[ -n "${ROW_RELEASE_SERVER_BUNDLE:-}" ]]; then
  case "$DEB_ARCH" in
    amd64) server_target="linux-x86_64" ;;
    arm64|i386|armhf) server_target="linux-$DEB_ARCH" ;;
    *) echo "Embedded server bundle is unsupported for Debian $DEB_ARCH" >&2; exit 1 ;;
  esac
  deb_depends="$("$PYTHON_BIN" scripts/moba_debian_server_payload.py \
    --bundle "$ROW_RELEASE_SERVER_BUNDLE" --debian-root "$DEB_ROOT" --target "$server_target" \
    --extra-relationships "$xvfb_depends" \
    "${server_extra_executables[@]}")"
elif [[ -n "$xvfb_depends" ]] || (( ${#mobapt_executables[@]} )); then
  deb_depends="$("$PYTHON_BIN" scripts/debian_native_dependencies.py \
    --extra-relationships "$xvfb_depends" "$ROW_BIN" "${mobapt_executables[@]}")"
else
  deb_depends="$launcher_depends"
fi
mkdir -p "$DEB_ROOT/DEBIAN"
INSTALLED_SIZE="$(du -ks "$DEB_ROOT/usr" | awk '{print $1}')"
cat > "$DEB_ROOT/DEBIAN/control" <<EOF
Package: remote-ops-workspace
Version: $VERSION
Section: utils
Priority: optional
Architecture: $DEB_ARCH
Installed-Size: $INSTALLED_SIZE
Maintainer: Remote Ops Workspace Contributors <maintainers@example.invalid>
Depends: $deb_depends
EOF
cat >> "$DEB_ROOT/DEBIAN/control" <<'EOF'
Description: Operator-first remote terminal and connection workspace
 Remote Ops Workspace provides a CLI and adapter-first workflows for SSH, RDP,
 VNC, SFTP, Mosh, Telnet, X11, SPICE, X2Go, ICA, HTTP/HTTPS, serial consoles,
 raw sockets, layouts, vaults, snippets, sync, GUI, and Web/PWA workflows.
EOF

DEB="$OUT_DIR/remote-ops-workspace-v${VERSION}-linux-${DEB_ARCH}.deb"
dpkg-deb --root-owner-group --build "$DEB_ROOT" "$DEB"
if [[ -n "${ROW_RELEASE_SERVER_BUNDLE:-}" ]]; then
  "$PYTHON_BIN" scripts/moba_debian_server_payload.py \
    --bundle "$DEB_ROOT/usr/lib/remote-ops-workspace/servers" --deb "$DEB" --target "$server_target"
fi

RPMBUILD="$BUILD_DIR/rpmbuild"
mkdir -p "$RPMBUILD/BUILD" "$RPMBUILD/BUILDROOT" "$RPMBUILD/RPMS" "$RPMBUILD/SOURCES" "$RPMBUILD/SPECS" "$RPMBUILD/SRPMS"
SPEC="$RPMBUILD/SPECS/remote-ops-workspace.spec"
rpm_requires="$("$PYTHON_BIN" -m scripts.rpm_native_dependencies "$ROW_BIN")"
cat > "$SPEC" <<EOF
Name: remote-ops-workspace
Version: $VERSION
Release: 1%{?dist}
Summary: Operator-first remote terminal and connection workspace
License: 0BSD
BuildArch: $RPM_ARCH
$rpm_requires

# The onefile executable has already been finalized and inspected by PyInstaller.
# Preserve its complete bytes, including ELF metadata and the embedded CArchive.
%global __brp_strip %{nil}
%global __brp_strip_comment_note %{nil}

%description
Remote Ops Workspace provides a CLI and adapter-first workflows for SSH, RDP,
VNC, SFTP, Mosh, Telnet, X11, SPICE, X2Go, ICA, HTTP/HTTPS, serial consoles,
raw sockets, layouts, vaults, snippets, sync, GUI, and Web/PWA workflows.

%install
mkdir -p %{buildroot}/usr/bin
mkdir -p %{buildroot}/usr/share/doc/remote-ops-workspace
cp "$PKGROOT/usr/bin/row" %{buildroot}/usr/bin/row
cp "$PKGROOT/usr/share/doc/remote-ops-workspace/LICENSE" %{buildroot}/usr/share/doc/remote-ops-workspace/LICENSE
cp "$PKGROOT/usr/share/doc/remote-ops-workspace/NOTICE" %{buildroot}/usr/share/doc/remote-ops-workspace/NOTICE
cp "$PKGROOT/usr/share/doc/remote-ops-workspace/THIRD_PARTY_NOTICES.md" %{buildroot}/usr/share/doc/remote-ops-workspace/THIRD_PARTY_NOTICES.md
cp "$PKGROOT/usr/share/doc/remote-ops-workspace/README.md" %{buildroot}/usr/share/doc/remote-ops-workspace/README.md
cp "$PKGROOT/usr/share/doc/remote-ops-workspace/RELEASE_TARGET.md" %{buildroot}/usr/share/doc/remote-ops-workspace/RELEASE_TARGET.md
cp -a "$PKGROOT/usr/share/doc/remote-ops-workspace/licenses" %{buildroot}/usr/share/doc/remote-ops-workspace/
find "%{buildroot}" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +

%check
cmp "$PKGROOT/usr/bin/row" %{buildroot}/usr/bin/row

%files
%dir /usr/share/doc/remote-ops-workspace
/usr/bin/row
/usr/share/doc/remote-ops-workspace/LICENSE
/usr/share/doc/remote-ops-workspace/NOTICE
/usr/share/doc/remote-ops-workspace/THIRD_PARTY_NOTICES.md
/usr/share/doc/remote-ops-workspace/README.md
/usr/share/doc/remote-ops-workspace/RELEASE_TARGET.md
%license /usr/share/doc/remote-ops-workspace/licenses
EOF

# Use the release timestamp and a stable BuildHost across runners.
rpmbuild --define "_topdir $RPMBUILD" \
  --define "_build_id_links none" \
  --define "_buildhost reproducible" \
  --define "source_date_epoch_from_changelog 0" \
  --define "use_source_date_epoch_as_buildtime 1" \
  -bb "$SPEC"
RPM_SOURCE="$(find "$RPMBUILD/RPMS" -name '*.rpm' -type f | head -n 1)"
RPM="$OUT_DIR/remote-ops-workspace-v${VERSION}-linux-${RPM_ARCH}.rpm"
cp "$RPM_SOURCE" "$RPM"

APPDIR="$BUILD_DIR/Remote_Ops_Workspace.AppDir"
install -Dm755 "$ROW_BIN" "$APPDIR/usr/bin/row"
install -Dm644 "$ROOT/LICENSE" "$APPDIR/usr/share/doc/remote-ops-workspace/LICENSE"
install -Dm644 "$ROOT/NOTICE" "$APPDIR/usr/share/doc/remote-ops-workspace/NOTICE"
install -Dm644 "$ROOT/redistribution-evidence/THIRD_PARTY_NOTICES.md" "$APPDIR/usr/share/doc/remote-ops-workspace/THIRD_PARTY_NOTICES.md"
cp -a "$PKGROOT/usr/share/doc/remote-ops-workspace/licenses" "$APPDIR/usr/share/doc/remote-ops-workspace/"
{
  printf '#!/usr/bin/env sh\nminimum_glibc="%s"\n' "$minimum_glibc"
  cat <<'EOF'
if [ -n "$minimum_glibc" ]; then
  host_glibc="$(LC_ALL=C getconf GNU_LIBC_VERSION 2>/dev/null)" || host_glibc=""
  case "$host_glibc" in
    'glibc '*)
      host_glibc="${host_glibc#glibc }"
      older="$(LC_ALL=C awk -v host="$host_glibc" -v minimum="$minimum_glibc" 'BEGIN {
        if (host !~ /^[0-9]+(\.[0-9]+)+$/) exit
        host_count = split(host, actual, /\./)
        minimum_count = split(minimum, required, /\./)
        for (i = 1; i <= host_count || i <= minimum_count; i++) {
          if (actual[i] + 0 < required[i] + 0) { print "yes"; exit }
          if (actual[i] + 0 > required[i] + 0) exit
        }
      }' 2>/dev/null)" || older=""
      if [ "$older" = yes ]; then
        printf 'Remote Ops Workspace requires glibc %s or newer (found %s).\n' \
          "$minimum_glibc" "$host_glibc" >&2
        exit 1
      fi
      ;;
  esac
fi
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/row" "$@"
EOF
} > "$APPDIR/AppRun"
chmod +x "$APPDIR/AppRun"
cat > "$APPDIR/remote-ops-workspace.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Remote Ops Workspace
Exec=row
Icon=remote-ops-workspace
Categories=Network;Utility;
Terminal=true
EOF
cat > "$APPDIR/remote-ops-workspace.svg" <<'EOF'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <rect width="128" height="128" rx="18" fill="#12343b"/>
  <path d="M26 38h76v52H26z" fill="#ffffff"/>
  <path d="M35 49l16 15-16 15" fill="none" stroke="#12343b" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/>
  <path d="M59 78h31" fill="none" stroke="#12343b" stroke-width="8" stroke-linecap="round"/>
</svg>
EOF
mkdir -p "$APPDIR/usr/share/icons/hicolor/scalable/apps"
cp "$APPDIR/remote-ops-workspace.svg" "$APPDIR/usr/share/icons/hicolor/scalable/apps/remote-ops-workspace.svg"

APPIMAGE="$OUT_DIR/remote-ops-workspace-v${VERSION}-linux-${APPIMAGE_ARCH}.AppImage"
APPIMAGETOOL="${APPIMAGETOOL:-$BUILD_DIR/appimagetool-${APPIMAGE_ARCH}.AppImage}"
APPIMAGETOOL_VERSION="${APPIMAGETOOL_VERSION:-1.9.1}"
APPIMAGE_RUNTIME="${APPIMAGE_RUNTIME:-$BUILD_DIR/appimage-runtime-${APPIMAGE_ARCH}}"
APPIMAGE_RUNTIME_VERSION="${APPIMAGE_RUNTIME_VERSION:-20251108}"
if [[ "$APPIMAGETOOL_VERSION" != "1.9.1" ]]; then
  echo "APPIMAGETOOL_VERSION must remain pinned to reviewed release 1.9.1" >&2
  exit 1
fi
if [[ "$APPIMAGE_RUNTIME_VERSION" != "20251108" ]]; then
  echo "APPIMAGE_RUNTIME_VERSION must remain pinned to reviewed release 20251108" >&2
  exit 1
fi
APPIMAGETOOL_URL="https://github.com/AppImage/appimagetool/releases/download/${APPIMAGETOOL_VERSION}/appimagetool-${APPIMAGE_ARCH}.AppImage"
APPIMAGE_RUNTIME_URL="https://github.com/AppImage/type2-runtime/releases/download/${APPIMAGE_RUNTIME_VERSION}/runtime-${APPIMAGE_ARCH}"
case "$APPIMAGE_ARCH" in
  x86_64)
    EXPECTED_APPIMAGETOOL_SHA256="ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0"
    EXPECTED_APPIMAGE_RUNTIME_SHA256="2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"
    ;;
  aarch64)
    EXPECTED_APPIMAGETOOL_SHA256="f0837e7448a0c1e4e650a93bb3e85802546e60654ef287576f46c71c126a9158"
    EXPECTED_APPIMAGE_RUNTIME_SHA256="00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444"
    ;;
  i686)
    EXPECTED_APPIMAGETOOL_SHA256="7ad9ff47c203aae0149b18f6df9e3018b2e2f470ea644a0413e3ded39e9e3bdb"
    EXPECTED_APPIMAGE_RUNTIME_SHA256="e72ea0b140a0a16e680713238a6f30aad278b62c4ca17919c554864124515498"
    ;;
  armhf)
    EXPECTED_APPIMAGETOOL_SHA256="42b61cba5495d8aaf418a5c9a015a49b85ad92efabcbd3c341f1540440e4e23d"
    EXPECTED_APPIMAGE_RUNTIME_SHA256="e9060d37577b8a29914ec12d8740add24e19ff29012fb1fa0f60daf62db0688d"
    ;;
  *)
    echo "No reviewed appimagetool SHA-256 is pinned for architecture '$APPIMAGE_ARCH'" >&2
    exit 1
    ;;
esac
APPIMAGETOOL_SHA256="${APPIMAGETOOL_SHA256:-$EXPECTED_APPIMAGETOOL_SHA256}"
APPIMAGE_RUNTIME_SHA256="${APPIMAGE_RUNTIME_SHA256:-$EXPECTED_APPIMAGE_RUNTIME_SHA256}"
if [[ "$APPIMAGETOOL_SHA256" != "$EXPECTED_APPIMAGETOOL_SHA256" ]]; then
  echo "APPIMAGETOOL_SHA256 does not match the reviewed appimagetool ${APPIMAGETOOL_VERSION} ${APPIMAGE_ARCH} digest" >&2
  exit 1
fi
if [[ "$APPIMAGE_RUNTIME_SHA256" != "$EXPECTED_APPIMAGE_RUNTIME_SHA256" ]]; then
  echo "APPIMAGE_RUNTIME_SHA256 does not match the reviewed type-2 runtime ${APPIMAGE_RUNTIME_VERSION} ${APPIMAGE_ARCH} digest" >&2
  exit 1
fi
if [[ ! -f "$APPIMAGETOOL" ]]; then
  curl --proto '=https' --tlsv1.2 --fail --location --silent --show-error \
    --output "$APPIMAGETOOL" "$APPIMAGETOOL_URL"
fi
echo "${EXPECTED_APPIMAGETOOL_SHA256}  ${APPIMAGETOOL}" | sha256sum -c -
if [[ ! -f "$APPIMAGE_RUNTIME" ]]; then
  curl --proto '=https' --tlsv1.2 --fail --location --silent --show-error \
    --output "$APPIMAGE_RUNTIME" "$APPIMAGE_RUNTIME_URL"
fi
echo "${EXPECTED_APPIMAGE_RUNTIME_SHA256}  ${APPIMAGE_RUNTIME}" | sha256sum -c -
chmod +x "$APPIMAGETOOL"
ARCH="$APPIMAGE_ARCH" "$APPIMAGETOOL" --appimage-extract-and-run \
  --runtime-file "$APPIMAGE_RUNTIME" "$APPDIR" "$APPIMAGE"

TARBALL="$OUT_DIR/remote-ops-workspace-v${VERSION}-linux-${APPIMAGE_ARCH}-native.tar.gz"
LC_ALL=C tar -C "$PKGROOT" --sort=name --mtime="@$SOURCE_DATE_EPOCH" \
  --numeric-owner --owner=0 --group=0 -cf - usr | gzip -n > "$TARBALL"

"$PYTHON_BIN" - "$ROOT" "$VERSION" "$OUT_DIR" "$DEB" "$RPM" "$APPIMAGE" "$TARBALL" "$DEB_ARCH" "$RPM_ARCH" "$APPIMAGE_ARCH" "$UNAME_ARCH" "$HOST_ARCH" "$minimum_glibc" <<'PY'
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
version = sys.argv[2]
out_dir = Path(sys.argv[3])
deb = Path(sys.argv[4])
rpm = Path(sys.argv[5])
appimage = Path(sys.argv[6])
tarball = Path(sys.argv[7])
deb_arch = sys.argv[8]
rpm_arch = sys.argv[9]
appimage_arch = sys.argv[10]
requested_arch = sys.argv[11]
host_arch = sys.argv[12]
minimum_glibc = sys.argv[13]

def display_path(path: Path) -> str:
    resolved = path.resolve()
    checkout = root.resolve()
    if resolved.is_relative_to(checkout):
        return resolved.relative_to(checkout).as_posix()
    return resolved.as_posix()

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def add_integrity(item: dict[str, object]) -> dict[str, object]:
    path = out_dir / str(item["file"])
    item["size_bytes"] = path.stat().st_size
    item["sha256"] = sha256_file(path)
    return item

def write_checksums(paths: list[Path], checksum_path: Path) -> None:
    lines = [f"{sha256_file(path)}  {path.name}" for path in paths]
    checksum_path.write_text("\n".join(lines) + "\n", encoding="ascii")

manifest = [
    {
        "phase": "phase-4-linux-native",
        "target": f"linux-{deb_arch}-deb",
        "label": f"Linux {deb_arch} DEB",
        "architecture": deb_arch,
        "file": deb.name,
        "format": "deb",
        "install_command": f"sudo apt install ./{deb.name}",
        "notes": [
            "Debian/Ubuntu package containing the standalone row CLI.",
            f"Requested architecture: {requested_arch}; build host architecture: {host_arch}.",
        ],
    },
    {
        "phase": "phase-4-linux-native",
        "target": f"linux-{rpm_arch}-rpm",
        "label": f"Linux {rpm_arch} RPM",
        "architecture": rpm_arch,
        "file": rpm.name,
        "format": "rpm",
        "install_command": f"sudo rpm -Uvh {rpm.name}",
        "notes": [
            "Fedora/RHEL/openSUSE-style package containing the standalone row CLI.",
            f"Requested architecture: {requested_arch}; build host architecture: {host_arch}.",
        ],
    },
    {
        "phase": "phase-4-linux-native",
        "target": f"linux-{appimage_arch}-appimage",
        "label": f"Linux {appimage_arch} AppImage",
        "architecture": appimage_arch,
        "file": appimage.name,
        "format": "AppImage",
        "install_command": f"chmod +x {appimage.name} && ./{appimage.name} --version",
        "notes": [
            "Portable AppImage containing the standalone row CLI.",
            f"Requested architecture: {requested_arch}; build host architecture: {host_arch}.",
        ],
    },
    {
        "phase": "phase-4-linux-native",
        "target": f"linux-{appimage_arch}-native-tarball",
        "label": f"Linux {appimage_arch} native tarball",
        "architecture": appimage_arch,
        "file": tarball.name,
        "format": "tar.gz",
        "install_command": "Extract into a staging root or copy usr/bin/row into PATH.",
        "notes": [
            "Native Linux filesystem payload used by the package builders.",
            f"Requested architecture: {requested_arch}; build host architecture: {host_arch}.",
        ],
    },
]

if minimum_glibc:
    for item in manifest:
        if item["format"] in {"AppImage", "tar.gz"}:
            item["minimum_glibc"] = minimum_glibc

manifest = [add_integrity(item) for item in manifest]

manifest_path = out_dir / f"remote-ops-workspace-v{version}-linux-{appimage_arch}-native-manifest.json"
manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
checksums = out_dir / f"remote-ops-workspace-v{version}-linux-{appimage_arch}-native-SHA256SUMS.txt"
write_checksums([deb, rpm, appimage, tarball, manifest_path], checksums)
for path in (deb, rpm, appimage, tarball, manifest_path, checksums):
    print(f"created {display_path(path)}")
PY
