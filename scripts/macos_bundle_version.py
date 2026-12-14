"""Set the macOS app version before signing or verify an installed bundle read-only."""

from __future__ import annotations

import argparse
import plistlib
from pathlib import Path

VERSION_KEYS = ("CFBundleShortVersionString", "CFBundleVersion")


def bundle_version(path: Path, version: str, *, write: bool = False) -> None:
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular Info.plist file")
    raw = path.read_bytes()
    info = plistlib.loads(raw)
    if not isinstance(info, dict):
        raise ValueError("expected a dictionary in Info.plist")
    if write:
        # PyInstaller can leave the Finder version at 0.0.0 and omit the build.
        info.update(dict.fromkeys(VERSION_KEYS, version))
        fmt = plistlib.FMT_BINARY if raw.startswith(b"bplist00") else plistlib.FMT_XML
        path.write_bytes(plistlib.dumps(info, fmt=fmt, sort_keys=False))
        info = plistlib.loads(path.read_bytes())
    for key in VERSION_KEYS:
        if info.get(key) != version:
            raise ValueError(f"{key} is {info.get(key)!r}, expected {version!r}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plist", type=Path)
    parser.add_argument("version")
    parser.add_argument("--write", action="store_true", help="update the unsigned build before signing")
    args = parser.parse_args()
    try:
        bundle_version(args.plist, args.version, write=args.write)
    except (OSError, ValueError, plistlib.InvalidFileException) as exc:
        raise SystemExit(f"macOS app version check failed with {exc}") from exc


if __name__ == "__main__":
    main()
