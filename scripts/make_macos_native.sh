#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PYTHON_BIN="${PYTHON_BIN:-python3}"
DIST="${DIST:-native-dist/macos}"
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

ARCH="$(uname -m)"
case "$ARCH" in
  x86_64) ARTIFACT_ARCH="x64" ;;
  arm64|aarch64) ARTIFACT_ARCH="arm64" ;;
  *) ARTIFACT_ARCH="$ARCH" ;;
esac
if [[ -n "${EXPECTED_ARTIFACT_ARCH:-}" && "$ARTIFACT_ARCH" != "$EXPECTED_ARTIFACT_ARCH" ]]; then
  echo "EXPECTED_ARTIFACT_ARCH='${EXPECTED_ARTIFACT_ARCH}' does not match detected artifact architecture '${ARTIFACT_ARCH}'" >&2
  exit 1
fi

OUT_DIR="$ROOT/$DIST"
BUILD_DIR="$ROOT/build/native/macos"
PY_DIST="$BUILD_DIR/pyinstaller-dist"
PY_WORK="$BUILD_DIR/pyinstaller-work"
LAUNCHER="$BUILD_DIR/remote_ops_workspace_gui_launcher.py"
APP_NAME="Remote Ops Workspace"
MACOS_MINIMUM_VERSION="14.4.0"
APP_PATH="$PY_DIST/$APP_NAME.app"

macos_keychain_args=()
if [[ -n "${ROW_MACOS_SIGNING_KEYCHAIN:-}" ]]; then
  macos_keychain_args=(--keychain "$ROW_MACOS_SIGNING_KEYCHAIN")
fi

sign_macos_artifact() {
  if [[ "${ROW_REQUIRE_RELEASE_SIGNING:-0}" != "1" ]]; then
    codesign --force --deep --sign - "$1"
    return
  fi
  : "${ROW_MACOS_SIGN_IDENTITY:?Production signing requires ROW_MACOS_SIGN_IDENTITY}"
  codesign --force --deep --options runtime --timestamp --sign "$ROW_MACOS_SIGN_IDENTITY" ${macos_keychain_args[@]+"${macos_keychain_args[@]}"} "$1"
  codesign --verify --deep --strict --verbose=2 "$1"
}

create_macos_dmg() {
  local dmg_stage="$1"
  local dmg="$2"
  local dmg_tmp="$BUILD_DIR/$(basename "${dmg%.dmg}").tmp.dmg"
  local attempt
  local status=1

  rm -f "$dmg" "$dmg_tmp"
  hdiutil detach "/Volumes/$APP_NAME" -force >/dev/null 2>&1 || true
  for attempt in 1 2 3; do
    if hdiutil create -volname "$APP_NAME" -srcfolder "$dmg_stage" -format UDZO "$dmg_tmp"; then
      mv "$dmg_tmp" "$dmg"
      return
    else
      status=$?
    fi
    rm -f "$dmg_tmp"
    hdiutil detach "/Volumes/$APP_NAME" -force >/dev/null 2>&1 || true
    sleep "$((attempt * 3))"
  done
  return "$status"
}

if [[ "${ROW_REQUIRE_RELEASE_SIGNING:-0}" == "1" ]]; then
  "$PYTHON_BIN" scripts/check_pyqt6_compatibility.py --require-release-pins
fi

rm -rf "$BUILD_DIR"
mkdir -p "$OUT_DIR" "$PY_DIST" "$PY_WORK"

cat > "$LAUNCHER" <<'PY'
import sys

from remote_ops_workspace.cli import main

arguments = [argument for argument in sys.argv[1:] if not argument.startswith("-psn_")]
raise SystemExit(main(arguments or ["gui"]))
PY

"$PYTHON_BIN" -m PyInstaller \
  --clean \
  --noconfirm \
  --windowed \
  --name "$APP_NAME" \
  --distpath "$PY_DIST" \
  --workpath "$PY_WORK" \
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

if [[ ! -d "$APP_PATH" ]]; then
  echo "PyInstaller did not create $APP_PATH" >&2
  exit 1
fi

APP_INFO="$APP_PATH/Contents/Info.plist"
"$PYTHON_BIN" -I "$ROOT/scripts/macos_bundle_version.py" "$APP_INFO" "$VERSION" --write
if ! /usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion $MACOS_MINIMUM_VERSION" "$APP_INFO" 2>/dev/null; then
  /usr/libexec/PlistBuddy -c "Add :LSMinimumSystemVersion string $MACOS_MINIMUM_VERSION" "$APP_INFO"
fi

LICENSE_DIR="$APP_PATH/Contents/Resources/licenses"
mkdir -p "$LICENSE_DIR"
cp "$ROOT/LICENSE" "$LICENSE_DIR/LICENSE"
cp "$ROOT/NOTICE" "$LICENSE_DIR/NOTICE"
cp "$ROOT/redistribution-evidence/THIRD_PARTY_NOTICES.md" "$LICENSE_DIR/THIRD_PARTY_NOTICES.md"
cp "$ROOT/redistribution-evidence/PyQt6-GPL-3.0.txt" "$LICENSE_DIR/PyQt6-GPL-3.0.txt"
cp "$ROOT/redistribution-evidence/Qt-LGPL-3.0.txt" "$LICENSE_DIR/Qt-LGPL-3.0.txt"
cp "$ROOT/redistribution-evidence/Qt-Relinking.md" "$LICENSE_DIR/Qt-Relinking.md"
"$PYTHON_BIN" scripts/stage_runtime_licenses.py "$LICENSE_DIR/runtime" --profile desktop --gui-source-dir "$LICENSE_DIR"

sign_macos_artifact "$APP_PATH"

DMG_STAGE="$BUILD_DIR/dmg-stage"
mkdir -p "$DMG_STAGE"
cp -R "$APP_PATH" "$DMG_STAGE/"
ln -s /Applications "$DMG_STAGE/Applications"
cp "$ROOT/LICENSE" "$DMG_STAGE/LICENSE"
cp "$ROOT/NOTICE" "$DMG_STAGE/NOTICE"
cat > "$DMG_STAGE/RELEASE_TARGET.md" <<EOF
# macOS native release

Package: remote-ops-workspace
Version: v$VERSION
Target: macOS $ARTIFACT_ARCH
Minimum macOS version: $MACOS_MINIMUM_VERSION

This native package installs a PyInstaller app bundle for the PyQt6 desktop UI.
The bundled GUI uses PyQt6 under GPLv3 and Qt under LGPLv3. Full license texts,
third-party notices, and Qt relinking instructions are included in the app at
Contents/Resources/licenses.
Protocol sessions still depend on macOS system tools such as OpenSSH, XQuartz,
Microsoft Remote Desktop/FreeRDP, and VNC clients.

Production releases require Developer ID signing, notarization and stapling.
EOF

DMG="$OUT_DIR/remote-ops-workspace-v${VERSION}-macos-${ARTIFACT_ARCH}.dmg"
create_macos_dmg "$DMG_STAGE" "$DMG"

PKG_ROOT="$BUILD_DIR/pkgroot"
mkdir -p "$PKG_ROOT/Applications"
cp -R "$APP_PATH" "$PKG_ROOT/Applications/"
COMPONENT_PLIST="$BUILD_DIR/components.plist"
pkgbuild --analyze --root "$PKG_ROOT" "$COMPONENT_PLIST"
/usr/libexec/PlistBuddy -c "Set :0:BundleIsRelocatable false" "$COMPONENT_PLIST"
COMPONENT_PKG="$BUILD_DIR/remote-ops-workspace-component.pkg"
PKG="$OUT_DIR/remote-ops-workspace-v${VERSION}-macos-${ARTIFACT_ARCH}.pkg"
pkgbuild \
  --root "$PKG_ROOT" \
  --component-plist "$COMPONENT_PLIST" \
  --identifier "io.github.remoteopsworkspace.app" \
  --version "$VERSION" \
  --install-location "/" \
  "$COMPONENT_PKG"

PKG_REQUIREMENTS="$BUILD_DIR/pkg-requirements.plist"
cat > "$PKG_REQUIREMENTS" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0">
<dict>
  <key>os</key>
  <array><string>$MACOS_MINIMUM_VERSION</string></array>
</dict>
</plist>
EOF
PKG_DISTRIBUTION="$BUILD_DIR/pkg-distribution.xml"
productbuild --synthesize --product "$PKG_REQUIREMENTS" --package "$COMPONENT_PKG" "$PKG_DISTRIBUTION"
productbuild --distribution "$PKG_DISTRIBUTION" --package-path "$BUILD_DIR" "$PKG"

if [[ "${ROW_REQUIRE_RELEASE_SIGNING:-0}" == "1" ]]; then
  : "${ROW_MACOS_INSTALLER_SIGN_IDENTITY:?Production signing requires ROW_MACOS_INSTALLER_SIGN_IDENTITY}"
  : "${ROW_MACOS_NOTARY_PROFILE:?Production signing requires ROW_MACOS_NOTARY_PROFILE}"
  SIGNED_PKG="$BUILD_DIR/$(basename "$PKG").signed"
  productsign --sign "$ROW_MACOS_INSTALLER_SIGN_IDENTITY" ${macos_keychain_args[@]+"${macos_keychain_args[@]}"} "$PKG" "$SIGNED_PKG"
  mv "$SIGNED_PKG" "$PKG"
  codesign --timestamp --sign "$ROW_MACOS_SIGN_IDENTITY" ${macos_keychain_args[@]+"${macos_keychain_args[@]}"} \
    --identifier io.github.remoteopsworkspace.app.diskimage "$DMG"
  "$PYTHON_BIN" scripts/macos_notarization.py "$PKG" "$BUILD_DIR/notary-pkg.json"
  "$PYTHON_BIN" scripts/macos_notarization.py "$DMG" "$BUILD_DIR/notary-dmg.json"
fi

"$PYTHON_BIN" - "$ROOT" "$VERSION" "$DMG" "$PKG" "$ARTIFACT_ARCH" "$OUT_DIR" "${ROW_REQUIRE_RELEASE_SIGNING:-0}" "$BUILD_DIR" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
version = sys.argv[2]
dmg = Path(sys.argv[3])
pkg = Path(sys.argv[4])
arch = sys.argv[5]
out_dir = Path(sys.argv[6])
production_signing = sys.argv[7] == "1"
build_dir = Path(sys.argv[8])
sys.path.insert(0, str(root / "scripts"))
from macos_notarization import check_release_receipt, sha256_file

signing = {
    "release_channel": "production-signed" if production_signing else "unsigned-preview",
    "production_trusted": production_signing,
    "developer_id_verified": production_signing,
    "notarized": production_signing,
    "stapled": production_signing,
}

def repo_path(path: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()

def add_integrity(item: dict[str, object]) -> dict[str, object]:
    path = root / str(item["file"])
    item["size_bytes"] = path.stat().st_size
    item["sha256"] = sha256_file(path)
    return item

def write_checksums(paths: list[Path], checksum_path: Path) -> None:
    lines = [f"{sha256_file(path)}  {path.name}" for path in paths]
    checksum_path.write_text("\n".join(lines) + "\n", encoding="ascii")

manifest = [
    {
        "phase": "phase-3-macos-native",
        "target": f"macos-{arch}-dmg",
        "label": f"macOS {arch} DMG",
        "file": repo_path(dmg),
        "format": "dmg",
        "install_command": "Open the DMG and drag the app to Applications.",
        "signing": signing,
        "notes": (
            ["Developer ID signed, notarized, and stapled PyInstaller app bundle."]
            if production_signing
            else ["Ad-hoc signed PyInstaller app bundle; not trusted for production distribution."]
        ),
    },
    {
        "phase": "phase-3-macos-native",
        "target": f"macos-{arch}-pkg",
        "label": f"macOS {arch} PKG",
        "file": repo_path(pkg),
        "format": "pkg",
        "install_command": f"sudo installer -pkg {pkg.name} -target /",
        "signing": signing,
        "notes": (
            ["Developer ID signed, notarized, and stapled installer for managed deployment."]
            if production_signing
            else ["Unsigned preview installer; not trusted for production distribution."]
        ),
    },
]

manifest = [add_integrity(item) for item in manifest]
if production_signing:
    for item in manifest:
        receipt_path = build_dir / f"notary-{item['format']}.json"
        receipt = json.loads(receipt_path.read_bytes())
        check_release_receipt(receipt, archive=Path(item["file"]).name, stapled_sha256=item["sha256"])
        item["notarization"] = receipt

manifest_path = out_dir / f"remote-ops-workspace-v{version}-macos-{arch}-native-manifest.json"
manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
checksums = out_dir / f"remote-ops-workspace-v{version}-macos-{arch}-native-SHA256SUMS.txt"
write_checksums([dmg, pkg, manifest_path], checksums)
print(f"created {repo_path(dmg)}")
print(f"created {repo_path(pkg)}")
print(f"created {repo_path(manifest_path)}")
print(f"created {repo_path(checksums)}")
PY
