#!/usr/bin/env python3
"""Write deterministic, boundary-aware GitHub release notes.

Release assets are only useful when a consumer can tell which channel they are
getting and which compatibility claims are actually proven.  This helper is
called by the release workflow after the asset gate and before attestation so
the release page cannot silently omit that context.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
TAG_RE = re.compile(r"v\d+\.\d+\.\d+\Z")
GOAL_TARGETS = (
    "linux-i386",
    "linux-armhf",
    "windows-xp-native-x86",
    "windows-xp-native-x64",
)


def load_json(root: Path, relative: str) -> dict[str, object]:
    value = json.loads((root / relative).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{relative} must contain a JSON object")
    return value


def preview_source_archives(root: Path, *, tag: str) -> dict[str, dict[str, str]]:
    evidence_root = root / "redistribution-evidence"
    manifest = load_json(root, "redistribution-evidence/preview.json")
    if manifest.get("release_tag") != tag or manifest.get("channel") != "gpl-lgpl":
        raise ValueError("unsigned preview redistribution evidence does not match the release tag")
    materials = manifest.get("materials")
    if not isinstance(materials, dict):
        raise ValueError("preview redistribution materials are missing")
    result: dict[str, dict[str, str]] = {}
    for key in ("pyqt6_source", "qt_source"):
        item = materials.get(key)
        if not isinstance(item, dict) or set(item) != {"file", "sha256"}:
            raise ValueError(f"preview redistribution material {key} is malformed")
        relative = item["file"]
        if not isinstance(relative, str) or Path(relative).name != relative:
            raise ValueError(f"preview redistribution material {key} must be a flat file")
        path = evidence_root / relative
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"preview redistribution material {key} is missing")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != item["sha256"]:
            raise ValueError(f"preview redistribution material {key} digest differs")
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            raise ValueError(f"preview source record {key} is malformed")
        url = record.get("url")
        parsed = urlsplit(url) if isinstance(url, str) else None
        source_digest = record.get("sha256")
        filename = record.get("filename")
        version = record.get("version")
        if (
            parsed is None or parsed.scheme != "https" or not parsed.hostname
            or not isinstance(source_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", source_digest)
            or not isinstance(filename, str) or not isinstance(version, str)
        ):
            raise ValueError(f"preview source record {key} is incomplete")
        result[key] = {
            "filename": filename,
            "url": url,
            "sha256": source_digest,
            "version": version,
        }
    return result


def accepted_target_ids(registry: dict[str, object], *, tag: str) -> set[str]:
    accepted = registry.get("accepted_evidence", [])
    if not isinstance(accepted, list):
        return set()
    result: set[str] = set()
    for item in accepted:
        if (
            isinstance(item, dict)
            and item.get("status") == "accepted"
            and item.get("readiness_percent") == 100.0
            and item.get("release_tag") == tag
            and item.get("target") in GOAL_TARGETS
        ):
            result.add(item["target"])
    return result


def moba_counts(
    root: Path, registry: dict[str, object], *, tag: str, repository: str,
) -> tuple[int, int]:
    checker_path = root / "scripts" / "check_mobaxterm_parity_evidence.py"
    spec = importlib.util.spec_from_file_location("moba_parity_checker_for_release_notes", checker_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load MobaXterm parity article catalog")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    required = module.ARTICLE_SPECS
    accepted = registry.get("accepted_evidence", [])
    accepted_articles = set()
    if isinstance(accepted, list):
        for item in accepted:
            if not isinstance(item, dict) or item.get("release_tag") != tag or module.check_record(item):
                continue
            if item["release_source"]["repository"].casefold() == repository.casefold():
                accepted_articles.add(item["article_id"])
    return len(accepted_articles), len(required)


def write_notes(
    *,
    tag: str,
    channel: str,
    repository: str,
    output: Path,
    root: Path | None = None,
    protected_platform_registry: Path | None = None,
) -> None:
    if not TAG_RE.fullmatch(tag):
        raise ValueError(f"release tag must be vX.Y.Z, got {tag!r}")
    if channel not in {"production-signed", "unsigned-preview"}:
        raise ValueError(f"unsupported release channel: {channel!r}")
    if not repository or "/" not in repository or repository.startswith("/"):
        raise ValueError("repository must be owner/name")

    source_root = (root or ROOT).resolve()
    matrix = load_json(source_root, "configs/release_matrix.json")
    if protected_platform_registry is None:
        platform_registry = load_json(source_root, "configs/platform_verified_evidence.json")
    else:
        if protected_platform_registry.is_symlink() or not protected_platform_registry.is_file():
            raise ValueError("protected platform registry must be a regular non-symlink file")
        value = json.loads(protected_platform_registry.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("protected platform registry must contain a JSON object")
        platform_registry = value
    moba_registry = load_json(source_root, "configs/mobaxterm_parity_evidence.json")
    accepted_platform = accepted_target_ids(platform_registry, tag=tag)
    missing_platform = [target for target in GOAL_TARGETS if target not in accepted_platform]
    moba_accepted_count, moba_required_count = moba_counts(
        source_root, moba_registry, tag=tag, repository=repository,
    )

    default_release = matrix.get("default_github_release", {})
    if not isinstance(default_release, dict):
        raise ValueError("release matrix default_github_release must be an object")
    source = default_release.get("source_and_python", {})
    native = default_release.get("native_jobs", [])
    source_bundles = source.get("target_bundles", []) if isinstance(source, dict) else []
    native_jobs = native if isinstance(native, list) else []
    source_names = ", ".join(
        str(item.get("target", item)) if isinstance(item, dict) else str(item)
        for item in source_bundles
    ) or "source/Python bundles"
    native_names = ", ".join(
        str(item.get("job", item.get("platform", item))) if isinstance(item, dict) else str(item)
        for item in native_jobs
    ) or "native installers"

    if channel == "production-signed":
        channel_section = (
            "**Channel: production-signed.** Windows artifacts are Authenticode-signed and "
            "macOS artifacts are signed/notarized by the protected release environment. "
            "Verify the published checksums, SBOM, and GitHub artifact attestation before deployment."
        )
    else:
        channel_section = (
            "**Channel: unsigned preview.** This lane does not use production signing or notarization credentials. "
            "Native installers are for testing only and must not be treated as trusted production artifacts. "
            "Use a signed release for production deployment."
        )

    preview_support_lines: list[str] = []
    license_lines: list[str] = []
    if channel == "unsigned-preview":
        preview_support_lines = [
            "- Debian preview packages omit the bundled Xvfb runtime, offline MobApt cache, "
            "and the separate embedded server bundle."
        ]
        sources = preview_source_archives(source_root, tag=tag)
        pyqt_source = sources["pyqt6_source"]
        qt_source = sources["qt_source"]
        license_lines = [
            "",
            "## GUI package licenses and corresponding source",
            "",
            "Windows x64/ARM64 and macOS GUI packages combine the application with PyQt6 under GPLv3 and Qt under LGPLv3. The project source remains available under its existing 0BSD license. Full GPLv3/LGPLv3 texts and Qt relinking instructions are included in each GUI package.",
            f"- PyQt6 {pyqt_source['version']} source: [{pyqt_source['filename']}]({pyqt_source['url']}) — SHA-256 `{pyqt_source['sha256']}`.",
            f"- Qt {qt_source['version']} source: [{qt_source['filename']}]({qt_source['url']}) — SHA-256 `{qt_source['sha256']}`.",
        ]

    lines = [
        f"# {tag}",
        "",
        channel_section,
        "",
        f"[Read the changelog for {tag}](https://github.com/{repository}/blob/{tag}/CHANGELOG.md)",
        "",
        "## Included release families",
        "",
        f"- Source/Python: {source_names}.",
        f"- Native jobs: {native_names}.",
        "- Every published file is validated against the release matrix and accompanied by SHA-256 checksums; the source/Python environment also includes an SBOM.",
        "",
        "## Support boundaries",
        "",
        "- Native macOS DMG and PKG packages require macOS 14.4 or later.",
        *preview_support_lines,
        (
            "- The signed promotion registry proves accepted native-host evidence for all "
            "required Linux i386, Linux armhf, and Windows XP x86/x64 targets."
            if not missing_platform
            else "- The release does not claim verified native-host readiness for protected "
            "targets absent from the selected release evidence registry."
        ),
        f"- Protected platform evidence accepted for this source is {len(accepted_platform)}/{len(GOAL_TARGETS)} targets; missing: {', '.join(missing_platform) or 'none'}.",
        "- Legacy XP compatibility remains isolated and opt-in; modern platform security defaults are not weakened.",
        f"- Strict MobaXterm parity evidence accepted for this source is {moba_accepted_count}/{moba_required_count} tracked articles.",
        "",
        "## Verification",
        "",
        f"- Release page: https://github.com/{repository}/releases/tag/{tag}",
        f"- Verify the source and release matrix with `python scripts/verify.py --quick --no-cli-smoke --release-tag {tag}`.",
        "- For protected-platform promotion, run the evidence source-ref, accepted-record, release-asset, and remote byte-provenance gates documented in `docs/PLATFORM_SUPPORT.md`; do not substitute candidate builds for accepted host evidence.",
        "",
        "This release note is generated from the frozen source commit's release matrix and the selected evidence registry. It intentionally reports missing evidence instead of inferring support from a successful candidate build.",
        *license_lines,
        "",
    ]
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--channel", choices=("production-signed", "unsigned-preview"), required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--root",
        type=Path,
        help="immutable release-source checkout containing configs/ and scripts/",
    )
    parser.add_argument(
        "--protected-platform-registry",
        type=Path,
        help="exact protected-platform registry from the pinned signed evidence commit",
    )
    args = parser.parse_args()
    write_notes(
        tag=args.tag,
        channel=args.channel,
        repository=args.repository,
        output=args.out,
        root=args.root,
        protected_platform_registry=args.protected_platform_registry,
    )
    print(f"wrote release notes: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
