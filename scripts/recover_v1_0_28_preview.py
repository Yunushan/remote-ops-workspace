#!/usr/bin/env python3
"""Publish only the already-built unsigned v1.0.28 tag after its recovery audit."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlencode

REPO = "Yunushan/remote-ops-workspace"
TAG = "v1.0.28"
SHA = "3d33c21af25b7a20675031fc727c8dbe8b0218fc"
BUILD_RUN = 46623585992
BUILD_WORKFLOW = ".github/workflows/versioned-unsigned-release.yml"
RECOVERY_WORKFLOW = ".github/workflows/recover-v1.0.28-preview.yml"
PUBLISH_JOB = 142566913327
PREDICATE_TYPE = f"https://github.com/{REPO}/attestations/unsigned-preview-recovery/v1"
NATIVE_TARGETS = (
    "windows-x86", "windows-x64", "windows-arm64", "macos-x64", "macos-arm64",
    "linux-x86_64", "linux-aarch64",
)
ASSET_NAMES = {"release-source-python"} | {
    f"release-{system}-native-{arch}" for system, arch in (target.split("-", 1) for target in NATIVE_TARGETS)
}
LICENSE_NAMES = {f"preview-license-{target}" for target in NATIVE_TARGETS}
DIAGNOSTIC_NAMES = {
    f"release-{system}-gui-smoke-{arch}"
    for system in ("windows", "macos")
    for arch in ("x64", "arm64")
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def gh(*args: str) -> str:
    return subprocess.check_output(["gh", *args], text=True, encoding="utf-8", timeout=90)


def api(path: str, *args: str) -> dict:
    return json.loads(gh("api", f"repos/{REPO}/{path}", *args))


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_coordinates() -> int:
    expected = {
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_ACTOR": "Yunushan",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_WORKFLOW_REF": f"{REPO}/{RECOVERY_WORKFLOW}@refs/heads/main",
    }
    for name, value in expected.items():
        require(os.environ.get(name) == value, f"Unexpected {name}")
    tag = api(f"git/ref/tags/{TAG}")
    require(tag["object"] == {
        "sha": SHA, "type": "commit", "url": f"https://api.github.com/repos/{REPO}/git/commits/{SHA}"
    }, "Protected tag does not resolve directly to the authorized commit")
    return int(os.environ["GITHUB_RUN_ID"])


def require_unused_tag() -> None:
    tags = gh("api", f"repos/{REPO}/releases?per_page=100", "--paginate", "--jq", ".[].tag_name")
    require(TAG not in tags.splitlines(), "Release or draft already exists for the protected tag")


def verified_build_archives() -> list[dict]:
    run = api(f"actions/runs/{BUILD_RUN}")
    require(
        run["head_repository"]["full_name"] == REPO
        and (run["head_sha"], run["head_branch"], run["event"]) == (SHA, TAG, "workflow_dispatch")
        and (run["status"], run["conclusion"], run["run_attempt"]) == ("completed", "failure", 1)
        and run["path"].split("@", 1)[0] == BUILD_WORKFLOW,
        "Archived run is not the authorized tagged build",
    )
    jobs = api(f"actions/runs/{BUILD_RUN}/attempts/1/jobs?per_page=100")
    require(jobs["total_count"] == len(jobs["jobs"]) == 10, "Unexpected tagged build job inventory")
    [publisher] = [job for job in jobs["jobs"] if job["id"] == PUBLISH_JOB]
    require(publisher["conclusion"] == "failure", "Unexpected original publisher conclusion")
    require(
        [step["name"] for step in publisher["steps"] if step["conclusion"] == "failure"]
        == ["Require exact-artifact preview redistribution evidence"],
        "Tagged build did not stop at the recorded RPM audit",
    )
    require(all(job["conclusion"] == "success" for job in jobs["jobs"] if job["id"] != PUBLISH_JOB),
            "One or more tagged build jobs did not pass")
    payload = api(f"actions/runs/{BUILD_RUN}/artifacts?per_page=100")
    records = payload["artifacts"]
    names = {row["name"] for row in records}
    expected = ASSET_NAMES | LICENSE_NAMES
    require(payload["total_count"] == len(records) == len(names), "Incomplete or duplicate build archive list")
    require(names - DIAGNOSTIC_NAMES == expected, "Unexpected tagged release or license archive inventory")
    return [row for row in records if row["name"] in expected]


def stage_archive(root: Path, work: Path, record: dict) -> dict:
    name = record["name"]
    require(
        not record["expired"] and record["workflow_run"]["id"] == BUILD_RUN
        and record["workflow_run"]["head_sha"] == SHA
        and re.fullmatch(r"sha256:[a-f0-9]{64}", record["digest"]) is not None,
        f"Untrusted archive metadata for {name}",
    )
    archive = work / f"{name}.zip"
    artifact_id = int(record["id"])
    with archive.open("xb") as stream:
        subprocess.run(["gh", "api", f"repos/{REPO}/actions/artifacts/{artifact_id}/zip"],
                       stdout=stream, timeout=300, check=True)
    require(
        archive.stat().st_size == record["size_in_bytes"] and f"sha256:{digest(archive)}" == record["digest"],
        f"Archive hash or length changed for {name}",
    )
    dest = root / ("assets" if name in ASSET_NAMES else "licenses")
    with zipfile.ZipFile(archive) as package:
        for info in package.infolist():
            member = info.filename
            require(bool(re.fullmatch(r"[A-Za-z0-9_.-]+", member)) and member not in {".", ".."}
                    and info.file_size > 0, f"Unexpected member in {name}: {member}")
            with package.open(info) as source, (dest / member).open("xb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
    return {"id": artifact_id, "name": name, "digest": record["digest"]}


def stage(root: Path) -> None:
    recovery_run = verify_coordinates()
    require_unused_tag()
    records = verified_build_archives()
    (root / "assets").mkdir(parents=True)
    (root / "licenses").mkdir()
    with tempfile.TemporaryDirectory(dir=root) as scratch, concurrent.futures.ThreadPoolExecutor(4) as pool:
        archives = list(pool.map(lambda record: stage_archive(root, Path(scratch), record), records))
    predicate = {
        "release": {"repository": REPO, "tag": TAG, "source_sha": SHA},
        "build": {"workflow": BUILD_WORKFLOW, "run_id": BUILD_RUN, "attempt": 1, "archives": archives},
        "recovery": {"workflow": RECOVERY_WORKFLOW, "run_id": recovery_run, "attempt": 1},
    }
    (root / "predicate.json").write_text(json.dumps(predicate, indent=2) + "\n", encoding="utf-8")


def check_release(payload: dict, *, draft: bool, marker: str) -> None:
    require(
        payload["name"] == f"{TAG} (UNSIGNED PREVIEW)" and payload["tag_name"] == TAG
        and payload["target_commitish"] == SHA and payload["draft"] is draft
        and payload["prerelease"] is True and marker in payload["body"],
        "Release identity, source or flags differ from the recovery request",
    )


def upload_assets(root: Path, release_id: int, checksums: dict[str, str]) -> dict:
    expected = {}
    for name, checksum in sorted(checksums.items()):
        asset = root / "assets" / name
        require(digest(asset) == checksum, f"Release audit no longer matches {name}")
        url = f"https://uploads.github.com/repos/{REPO}/releases/{release_id}/assets?{urlencode({'name': name})}"
        config = f'header = "Authorization: Bearer {os.environ["GH_TOKEN"]}"\n'
        result = subprocess.check_output(
            ["curl", "--config", "-", "--fail-with-body", "--silent", "--show-error", "--request", "POST",
             "--header", "Content-Type: application/octet-stream", "--data-binary", f"@{asset}", url],
            input=config, text=True, encoding="utf-8", timeout=300,
        )
        item = json.loads(result)
        expected[name] = {"name": name, "id": item["id"], "state": "uploaded",
                          "size": asset.stat().st_size, "digest": f"sha256:{checksum}"}
        require(all(item[key] == value for key, value in expected[name].items()),
                f"GitHub upload receipt differs for {name}")
    return expected


def check_uploaded_set(payload: dict, expected: dict) -> None:
    assets = payload["assets"]
    require(len(assets) == len(expected) and {asset["name"] for asset in assets} == set(expected),
            "GitHub asset names differ from the exact audit")
    require(all(all(asset[key] == value for key, value in expected[asset["name"]].items()) for asset in assets),
            "GitHub asset hashes, lengths or IDs differ from the exact audit")


def publish(root: Path) -> None:
    recovery_run = verify_coordinates()
    require_unused_tag()
    audit = json.loads((root / "redistribution.json").read_text(encoding="utf-8"))
    require((audit["release_tag"], audit["release_sha"], audit["repository"]) == (TAG, SHA, REPO),
            "Redistribution audit is not bound to this release")
    checksums = audit["assets_sha256"]
    require(len(checksums) == 48 and set(checksums) == {item.name for item in (root / "assets").iterdir()},
            "Recovered asset set differs from the full preview audit")
    require(all(digest(root / "assets" / name) == checksum for name, checksum in checksums.items()),
            "An asset changed after the redistribution audit")
    marker = f"<!-- remote-ops-unsigned-recovery:{TAG}:{SHA}:{BUILD_RUN}:{recovery_run} -->"
    notes = (root / "release-notes.md").read_text(encoding="utf-8")
    require("**Channel: unsigned preview.**" in notes, "Missing unsigned release notice")
    body = (f"{notes.rstrip()}\n\n## Exact build and publication source\n\n"
            f"- Source tag: `{TAG}`\n- Source commit: `{SHA}`\n"
            f"- Build run: https://github.com/{REPO}/actions/runs/{BUILD_RUN}/attempts/1\n"
            f"- Recovery and publication run: https://github.com/{REPO}/actions/runs/{recovery_run}/attempts/1\n\n"
            f"{marker}\n")
    request = root / "draft-request.json"
    request.write_text(json.dumps({"name": f"{TAG} (UNSIGNED PREVIEW)", "tag_name": TAG,
                                   "target_commitish": SHA, "body": body, "draft": True, "prerelease": True}),
                       encoding="utf-8")
    draft = api("releases", "--method", "POST", "--input", str(request))
    check_release(draft, draft=True, marker=marker)
    release_id = int(draft["id"])
    require(release_id > 0 and not draft["assets"], "Expected a new empty numeric draft")
    expected = upload_assets(root, release_id, checksums)
    release_path = f"releases/{release_id}"
    pending = api(release_path)
    check_release(pending, draft=True, marker=marker)
    check_uploaded_set(pending, expected)
    verify_coordinates()
    published = api(release_path, "--method", "PATCH", "--field", "draft=false", "--field", "prerelease=true")
    check_release(published, draft=False, marker=marker)
    check_uploaded_set(published, expected)
    require(published["immutable"] is True, "GitHub did not mark the release as immutable")
    verify_coordinates()
    print(f"Published {len(expected)} audited assets at {published['html_url']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["stage", "publish"])
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    {"stage": stage, "publish": publish}[args.phase](args.directory)
