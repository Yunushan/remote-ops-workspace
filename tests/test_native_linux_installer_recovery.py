"""Harmless data/orchestration fixtures: no native packages, sudo or row launch."""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import io
import json
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import managed_debian_qualification

REPO = Path.cwd()
DRAFT = REPO / ".tmp/native-linux-prior-transition-draft-20261002"


@pytest.fixture
def module():
    # At adoption load the canonical tracked controller, never a test-only copy.
    path = Path(__file__).resolve().parents[1] / "scripts/native_linux_installer_recovery.py"
    spec = importlib.util.spec_from_file_location("linux_transition_test", path)
    import sys

    result = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = result
    spec.loader.exec_module(result)
    return result


def tar_bytes(rows):
    result = io.BytesIO()
    with tarfile.open(fileobj=result, mode="w") as archive:
        for name, data, kind, mode, uid in rows:
            item = tarfile.TarInfo(name)
            item.type, item.mode, item.uid, item.gid = kind, mode, uid, 0
            item.linkname = "../outside" if kind in {tarfile.SYMTYPE, tarfile.LNKTYPE} else ""
            item.size = len(data) if kind == tarfile.REGTYPE else 0
            archive.addfile(item, io.BytesIO(data) if kind == tarfile.REGTYPE else None)
    return result.getvalue()


@pytest.mark.parametrize("path_prefix", ["", "native-dist/linux/", "../"])
def test_linux_recovery_manifest_binds_payload_by_safe_filename(module, tmp_path, path_prefix):
    version = "1.0.28"
    prefix = f"remote-ops-workspace-v{version}-linux-x86_64-native-"
    assets = {}
    records = []
    for filename in ("package.deb", "package.rpm", "package.AppImage", "package.tar.gz"):
        payload = tmp_path / filename
        payload.write_bytes(filename.encode("ascii"))
        assets[filename] = payload
        records.append({
            "file": path_prefix + filename,
            "size_bytes": payload.stat().st_size,
            "sha256": hashlib.sha256(payload.read_bytes()).hexdigest(),
        })
    manifest = tmp_path / (prefix + "manifest.json")
    manifest.write_text(json.dumps(records), encoding="utf-8")
    assets[manifest.name] = manifest
    checksums = tmp_path / (prefix + "SHA256SUMS.txt")
    checksums.write_text(
        "".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {name}\n" for name, path in assets.items()),
        encoding="ascii",
    )
    assets[checksums.name] = checksums

    if path_prefix == "../":
        with pytest.raises(module.EvidenceError, match="native-manifest-row-set"):
            module.verify_manifest(assets, version)
    else:
        module.verify_manifest(assets, version)


PREVIOUS_PAYLOAD_PATHS = (
    "usr/bin/row",
    "usr/share/doc/remote-ops-workspace/LICENSE",
    "usr/share/doc/remote-ops-workspace/NOTICE",
    "usr/share/doc/remote-ops-workspace/README.md",
    "usr/share/doc/remote-ops-workspace/RELEASE_TARGET.md",
)


def payload_rows(module, version="1.0.27"):
    return [
        (name if name != "." else "./", b"", tarfile.DIRTYPE, 0o755, 0)
        for name in sorted(module.DIRECTORIES)
    ] + [
        (
            name,
            b"harmless-fixture:" + name.encode(),
            tarfile.REGTYPE,
            0o755 if name == "usr/bin/row" else 0o644,
            0,
        )
        for name in (PREVIOUS_PAYLOAD_PATHS if version == "1.0.24" else module.FILES)
    ]


def control_rows(version="1.0.24"):
    fields = {
        "Package": "remote-ops-workspace",
        "Version": version,
        "Section": "utils",
        "Priority": "optional",
        "Architecture": "amd64",
        "Installed-Size": "1",
        "Maintainer": "fixture@example.invalid",
        "Description": "harmless fixture\n continuation",
    }
    raw = ("\n".join(name + ": " + value for name, value in fields.items()) + "\n").encode()
    return [("./", b"", tarfile.DIRTYPE, 0o755, 0), ("./control", raw, tarfile.REGTYPE, 0o644, 0)]


def test_default_plan_never_launches_or_writes(module, monkeypatch, capsys):
    monkeypatch.setattr(
        module.subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected launch")
    )
    monkeypatch.setattr(module, "save", lambda *a, **k: pytest.fail("unexpected receipt write"))
    assert module.main([]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "plan-only"


def test_local_run_refuses_without_spoofing_gate_or_mutation(module, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(
        module.platform, "machine", lambda: pytest.fail("unexpected platform probe")
    )
    monkeypatch.setattr(
        module.subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected launch")
    )
    monkeypatch.setattr(module, "save", lambda *a, **k: pytest.fail("unexpected receipt write"))
    assert module.main(["run", "--candidate-source-sha", "a" * 40]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "failure_code=hosted-ubuntu-x64-required" in output.err
    assert "no private command output published" in output.err


@pytest.mark.parametrize(
    "value", ["1.0", "01.0.27", "1.00.27", "1.0.27\n", "1.0.27-rc1", 3, "-1.0.1"]
)
def test_version_rejects_noncanonical(module, value):
    with pytest.raises(module.EvidenceError, match="noncanonical"):
        module.version_tuple(value)


def test_version_order_is_numeric(module):
    assert module.version_tuple("1.0.27") > module.version_tuple("1.0.24")
    assert module.version_tuple("1.10.0") > module.version_tuple("1.9.999")


@pytest.mark.parametrize("candidate", ["1.0.24", "1.0.23", "0.99.999"])
def test_same_or_older_candidate_is_not_an_upgrade(module, candidate):
    with pytest.raises(module.EvidenceError, match="not-newer"):
        module.require_newer_version(candidate)


@pytest.mark.parametrize(
    "name",
    [
        "../usr/bin/row",
        "/usr/bin/row",
        "usr//bin/row",
        "usr\\bin\\row",
        "usr/bin/../row",
        "././usr/bin/row",
        "usr/bin/row\x00",
        "usr/bin/row:stream",
    ],
)
def test_unsafe_payload_names(module, name):
    with pytest.raises(module.EvidenceError, match="unsafe"):
        module.member_name(name)


def test_genuine_shape_control_and_payload_are_data_only(module):
    module.control_identity(tar_bytes(control_rows()), "1.0.24")
    payload = module.payload_inventory(tar_bytes(payload_rows(module)), "1.0.27")
    assert len(payload.files) == 6
    assert payload.row_sha256 == hashlib.sha256(b"harmless-fixture:usr/bin/row").hexdigest()


@pytest.mark.parametrize(("version", "depends", "accepted"), [
    ("1.0.28", "libc6 (>= 2.38), zlib1g", True),
    ("1.0.24", "libc6 (>= 2.38), zlib1g", False),
    ("1.0.28", "libc6 | zlib1g", False),
    ("1.0.28", "libc6, unreviewed-package", False),
    ("1.0.28", "libc6,\n unreviewed-package", False),
])
def test_recovery_control_accepts_only_reviewed_candidate_libraries(module, version, depends, accepted):
    rows = control_rows(version)
    name, data, kind, mode, owner = rows[1]
    rows[1] = (name, data + f"Depends: {depends}\n".encode(), kind, mode, owner)
    if accepted:
        module.control_identity(tar_bytes(rows), version)
    else:
        with pytest.raises(module.EvidenceError):
            module.control_identity(tar_bytes(rows), version)


@pytest.mark.parametrize(
    "extra", ["postinst", "preinst", "prerm", "postrm", "triggers", "conffiles"]
)
def test_maintainer_scripts_and_controls_fail_closed(module, extra):
    rows = control_rows() + [(extra, b"never executed", tarfile.REGTYPE, 0o755, 0)]
    with pytest.raises(module.EvidenceError, match="unreviewed"):
        module.control_identity(tar_bytes(rows), "1.0.24")


@pytest.mark.parametrize("change", ["version", "arch", "duplicate", "link", "owner"])
def test_control_identity_and_types(module, change):
    rows = control_rows()
    if change == "version":
        rows = control_rows("1.0.27")
    elif change == "arch":
        name, data, kind, mode, uid = rows[1]
        rows[1] = (name, data.replace(b"amd64", b"arm64"), kind, mode, uid)
    elif change == "duplicate":
        rows.append(rows[1])
    elif change == "link":
        rows[1] = ("control", b"", tarfile.SYMTYPE, 0o644, 0)
    else:
        name, data, kind, mode, _ = rows[1]
        rows[1] = (name, data, kind, mode, 123)
    with pytest.raises(module.EvidenceError):
        module.control_identity(tar_bytes(rows), "1.0.24")


@pytest.mark.parametrize(
    "change",
    ["duplicate", "missing", "symlink", "hardlink", "fifo", "unexpected", "mode", "owner", "bound"],
)
@pytest.mark.parametrize("version", ["1.0.24", "1.0.27"])
def test_payload_exact_regular_bounded_files(module, change, version, monkeypatch):
    rows = payload_rows(module, version)
    index = next(i for i, row in enumerate(rows) if row[0] == "usr/bin/row")
    if change == "duplicate":
        rows.append(rows[index])
    elif change == "missing":
        rows.pop(index)
    elif change == "unexpected":
        rows.append(("etc/unreviewed", b"fixture", tarfile.REGTYPE, 0o644, 0))
    elif change == "bound":
        monkeypatch.setattr(module, "MAX_FILE", 2)
    else:
        name, data, kind, mode, owner = rows[index]
        kind = {
            "symlink": tarfile.SYMTYPE,
            "hardlink": tarfile.LNKTYPE,
            "fifo": tarfile.FIFOTYPE,
        }.get(change, kind)
        rows[index] = (
            name,
            data,
            kind,
            0o4755 if change == "mode" else mode,
            123 if change == "owner" else owner,
        )
    with pytest.raises(module.EvidenceError):
        module.payload_inventory(tar_bytes(rows), version)


def test_prior_package_requires_exact_observed_five_file_manifest(module):
    payload = module.payload_inventory(tar_bytes(payload_rows(module, "1.0.24")), "1.0.24")
    assert {row[0] for row in payload.files} == set(PREVIOUS_PAYLOAD_PATHS)
    assert len(payload.files) == 5
    assert payload.row_sha256 == hashlib.sha256(b"harmless-fixture:usr/bin/row").hexdigest()


@pytest.mark.parametrize("name", PREVIOUS_PAYLOAD_PATHS)
def test_prior_manifest_never_accepts_an_arbitrary_subset(module, name):
    rows = [row for row in payload_rows(module, "1.0.24") if row[0] != name]
    with pytest.raises(module.EvidenceError, match="files-incomplete"):
        module.payload_inventory(tar_bytes(rows), "1.0.24")


def test_prior_compatibility_does_not_allow_unpinned_six_file_layout(module):
    with pytest.raises(module.EvidenceError, match="unreviewed"):
        module.payload_inventory(tar_bytes(payload_rows(module)), "1.0.24")


def test_candidate_still_requires_third_party_notices(module):
    with pytest.raises(module.EvidenceError, match="files-incomplete"):
        module.payload_inventory(tar_bytes(payload_rows(module, "1.0.24")), "1.0.27")


@pytest.mark.parametrize(("version", "component", "kind", "mode", "accepted"), [
    ("1.0.28", "cpython", tarfile.REGTYPE, 0o644, True),
    ("1.0.24", "cpython", tarfile.REGTYPE, 0o644, False),
    ("1.0.28", "unknown", tarfile.REGTYPE, 0o644, False),
    ("1.0.28", "cpython", tarfile.REGTYPE, 0o755, False),
    ("1.0.28", "cpython", tarfile.SYMTYPE, 0o644, False),
])
def test_package_license_paths_preserve_stock_payload_restrictions(module, version, component, kind, mode, accepted):
    root = "usr/share/doc/remote-ops-workspace/licenses"
    license_file = f"{root}/{component}/LICENSE.txt"
    rows = payload_rows(module, version) + [
        (root, b"", tarfile.DIRTYPE, 0o755, 0),
        (f"{root}/{component}", b"", tarfile.DIRTYPE, 0o755, 0),
        (license_file, b"license fixture", kind, mode, 0),
    ]
    if accepted:
        payload = module.payload_inventory(tar_bytes(rows), version)
        assert license_file in {row[0] for row in payload.files}
    else:
        with pytest.raises(module.EvidenceError):
            module.payload_inventory(tar_bytes(rows), version)


@pytest.mark.parametrize(("library_count", "accepted"), [(19, True), (39, False)])
def test_package_member_limit_accommodates_staged_runtime_notices(module, library_count, accepted):
    root = "usr/share/doc/remote-ops-workspace/licenses"
    rows = payload_rows(module, "1.0.28") + [(root, b"", tarfile.DIRTYPE, 0o755, 0)]
    for index in range(library_count):
        component = f"{root}/system-libfixture{index}"
        rows.extend([
            (component, b"", tarfile.DIRTYPE, 0o755, 0),
            (f"{component}/copyright", b"Runtime license", tarfile.REGTYPE, 0o644, 0),
            (f"{component}/package-version.txt", b"1.0\n", tarfile.REGTYPE, 0o644, 0),
        ])
    archive = tar_bytes(rows)
    if accepted:
        payload = module.payload_inventory(archive, "1.0.28")
        assert len(payload.files) == len(module.FILES) + 2 * library_count
    else:
        with pytest.raises(module.EvidenceError, match="^payload-member-count-bound$"):
            module.payload_inventory(archive, "1.0.28")


@pytest.mark.parametrize("version", ["1.0.23", "1.0.024", "1.0.24\n"])
def test_compatibility_is_only_for_exact_reviewed_previous_version(module, version):
    with pytest.raises(module.EvidenceError):
        module.payload_inventory(tar_bytes(payload_rows(module, "1.0.24")), version)


@pytest.mark.parametrize("version", ["1.0.24", "1.0.27"])
@pytest.mark.parametrize("name", ["usr/share/doc", "usr/share/doc/remote-ops-workspace"])
def test_both_versions_still_require_every_owned_directory(module, version, name):
    rows = [row for row in payload_rows(module, version) if row[0] != name]
    with pytest.raises(module.EvidenceError, match="files-incomplete"):
        module.payload_inventory(tar_bytes(rows), version)


@pytest.mark.parametrize("version", ["1.0.24", "1.0.27"])
@pytest.mark.parametrize("fault", [None, "extra-doc", "missing-doc", "changed-bytes"])
def test_installed_documentation_matches_its_validated_version(module, version, fault, tmp_path):
    import os

    if os.name != "posix":
        pytest.skip("Actual POSIX installed mode verification")
    rows = payload_rows(module, version)
    payload = module.payload_inventory(tar_bytes(rows), version)
    for name, data, kind, mode, _ in rows:
        path = tmp_path / name
        if kind == tarfile.DIRTYPE:
            path.mkdir(parents=True, exist_ok=True)
        else:
            path.write_bytes(data)
        path.chmod(mode)
    docs = tmp_path / "usr/share/doc/remote-ops-workspace"
    if fault == "extra-doc":
        (docs / "unreviewed-document").write_bytes(b"unexpected")
    elif fault == "missing-doc":
        (docs / "NOTICE").unlink()
    elif fault == "changed-bytes":
        (docs / "NOTICE").write_bytes(b"different contents")
    if fault is None:
        module.verify_payload_files(tmp_path, payload)
    else:
        with pytest.raises((module.EvidenceError, FileNotFoundError)):
            module.verify_payload_files(tmp_path, payload)


@pytest.mark.parametrize("status", ["ii ", "rc ", "iU ", "iF ", "un "])
def test_any_dpkg_registration_refuses_before_install(module, status, tmp_path, monkeypatch):
    commands = SimpleNamespace(
        capture=lambda command, **kw: (
            f"remote-ops-workspace\t{status}\t1.0.24\tamd64\n".encode()
            if "dpkg-query" in command[0]
            else b""
        )
    )
    monkeypatch.setattr(module, "ROW", tmp_path / "row")
    monkeypatch.setattr(module, "DOCS", tmp_path / "docs")
    with pytest.raises(module.EvidenceError, match="registration"):
        module.assert_absent(commands)


@pytest.mark.parametrize("case", ["rpm", "row", "docs", "malformed"])
def test_rpm_paths_and_database_uncertainty_refuse(module, case, tmp_path, monkeypatch):
    row, docs = tmp_path / "row", tmp_path / "docs"
    if case in {"row", "docs"}:
        (row if case == "row" else docs).write_bytes(b"preexisting-user-state")
    commands = SimpleNamespace(
        capture=lambda command, **kw: (
            b"invalid\n"
            if case == "malformed"
            else b"remote-ops-workspace\t1.0.24\t1\tx86_64\n"
            if case == "rpm" and "rpm" in command[0]
            else b""
        )
    )
    monkeypatch.setattr(module, "ROW", row)
    monkeypatch.setattr(module, "DOCS", docs)
    with pytest.raises(module.EvidenceError):
        module.assert_absent(commands)
    if case in {"row", "docs"}:
        assert (row if case == "row" else docs).read_bytes() == b"preexisting-user-state"


def test_inventory_preserves_unknown_nested_locks_opaque_and_empty_dirs(module, tmp_path):
    home = tmp_path / "home"
    (home / "plugins/empty").mkdir(parents=True)
    (home / "servers").mkdir()
    (home / ".profiles.json.lock").write_bytes(b"known advisory")
    (home / "plugins/.plugin.lock").write_bytes(b"opaque\x00\xff")
    (home / "plugins/.profiles.json.lock").write_bytes(b"nested known basename is plugin state")
    (home / "plugins/.cron-server-state.worker.lock").write_bytes(b"plugin state")
    (home / "servers/crontab").write_bytes(b"# persistent schedule\n")
    before = module.inventory(home)
    (home / ".profiles.json.lock").write_bytes(b"changed advisory")
    for name in ("servers/.cron-server-state.json.lock", "servers/.iperf-server-state.json.lock",
                 "servers/.cron-server-state.worker.lock", "servers/.cron-server-state.control.lock",
                 "servers/.crontab.lock", ".server-preferences.json.lock"):
        (home / name).write_bytes(b"advisory")
    assert module.inventory(home) == before
    for name in ("plugins/.plugin.lock", "plugins/.profiles.json.lock", "plugins/.cron-server-state.worker.lock", "servers/crontab"):
        value = (home / name).read_bytes()
        (home / name).write_bytes(b"mutation")
        assert module.inventory(home) != before
        (home / name).write_bytes(value)
    (home / "plugins/empty").rmdir()
    assert module.inventory(home) != before


def test_wrong_native_bytes_prevent_any_launch(module, tmp_path, monkeypatch):
    row = tmp_path / "row"
    row.write_bytes(b"wrong executable bytes")
    commands = SimpleNamespace(capture=lambda *a, **kw: pytest.fail("native launched"))
    drill = module.Drill(tmp_path, commands, "a" * 40)
    drill.current = module.Payload(
        "1.0.24", (("usr/bin/row", 3, hashlib.sha256(b"old").hexdigest(), 0o755),)
    )
    monkeypatch.setattr(module, "ROW", row)
    monkeypatch.setattr(module, "installed_identity", lambda *a: None)
    with pytest.raises(module.EvidenceError, match="before-launch"):
        drill.command(row, ["--version"], {})
    assert drill.probes == []


def test_wrong_rescue_bytes_prevent_any_launch(module, tmp_path):
    row = tmp_path / "rescue"
    row.write_bytes(b"wrong")
    commands = SimpleNamespace(capture=lambda *a, **kw: pytest.fail("rescue launched"))
    drill = module.Drill(tmp_path, commands, "a" * 40)
    drill.rescue, drill.rescue_hash = row, hashlib.sha256(b"right").hexdigest()
    with pytest.raises(module.EvidenceError, match="before-launch"):
        drill.command(row, ["workspace", "backup"], {})


def test_uncertain_cleanup_cannot_query_or_purge(module, tmp_path):
    commands = SimpleNamespace(
        uncertain=True, capture=lambda *a, **kw: pytest.fail("cleanup command launched")
    )
    drill = module.Drill(tmp_path, commands, "a" * 40)
    drill.current = module.Payload("1.0.24", ())
    with pytest.raises(module.EvidenceError, match="uncertain"):
        drill.uninstall()
    assert drill.cleanup["process_tree_cleanup"] == "not-proven"


def test_private_environment_has_no_runner_tokens_loader_or_python_overrides(
    module, tmp_path, monkeypatch
):
    for key in (
        "GITHUB_TOKEN",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "PYTHONPATH",
        "PYTHONHOME",
        "ROW_HOME",
    ):
        monkeypatch.setenv(key, "private-sentinel")
    found = module.private_environment(tmp_path / "home", tmp_path, "vault", "backup")
    assert "private-sentinel" not in json.dumps(found)
    assert found["ROW_VAULT_PASSWORD"] == "vault"


def test_prior_pin_mutation_refused_before_network(module, tmp_path, monkeypatch):
    pins = json.loads(module.EXPECTED_PINS)
    pins["assets"][0]["size"] += 1
    path = tmp_path / module.PINS
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(pins), encoding="utf-8")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module.native, "api_json", lambda *a: pytest.fail("network request"))
    with pytest.raises(module.EvidenceError, match="immutable"):
        module.previous_assets(tmp_path)


def test_arm64_predecessor_pins_are_exact_before_download(module, tmp_path, monkeypatch):
    arch = module.ARM64
    pins = json.loads((module.ROOT / arch.pins).read_bytes())
    assert len(pins["assets"]) == 3
    deb = next(row for row in pins["assets"] if row["name"].endswith(".deb"))
    assert (deb["name"], deb["id"], deb["digest"]) == (
        "remote-ops-workspace-v1.0.24-linux-arm64.deb", 544041426,
        "sha256:8f5da332318532d7ac931f54b93db690c42e97a1213c7ae15522a3f9b91ba3a2",
    )
    monkeypatch.setattr(module, "ROOT", tmp_path)
    path = tmp_path / arch.pins
    path.parent.mkdir()
    path.write_text(json.dumps(pins))
    marker = {}
    monkeypatch.setattr(module.native, "api_json", lambda *_: {"prerelease": True, "immutable": False})
    monkeypatch.setattr(module.native, "previous_assets", lambda actual, _work: marker if actual == pins else None)
    checked = []
    monkeypatch.setattr(module, "verify_manifest", lambda *args: checked.append(args))
    assert module.previous_assets(tmp_path, arch) == (marker, pins)
    assert checked == [(marker, "1.0.24", arch)]
    deb["id"] += 1
    path.write_text(json.dumps(pins))
    monkeypatch.setattr(module.native, "api_json", lambda *_: pytest.fail("network request for changed pins"))
    with pytest.raises(module.EvidenceError, match="immutable-prior-pins-changed"):
        module.previous_assets(tmp_path, arch)


def file_snapshot(home):
    return {
        "dirs": [p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_dir()],
        "files": {
            p.relative_to(home).as_posix(): base64.b64encode(p.read_bytes()).decode()
            for p in home.rglob("*")
            if p.is_file()
        },
    }


def restore_snapshot(home, snapshot):
    home.mkdir()
    for name in snapshot["dirs"]:
        (home / name).mkdir(parents=True, exist_ok=True)
    for name, data in snapshot["files"].items():
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_bytes(base64.b64decode(data))


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "wrong-negative-reason",
        "omit-plugin-lock",
        "wrong-rollback-version",
        "snapshot-mutation",
    ],
)
def test_full_orchestration_prior_candidate_prior_and_restore_guards(
    module, tmp_path, monkeypatch, fault
):
    """Simulated CLI/storage only; asserts transition controller decisions."""
    fixture = json.loads(
        (REPO / "configs/workspace_recovery_fixture.json").read_text(encoding="utf-8")
    )
    calls, snapshots = [], {}

    def worker(runtime, home, payload):
        if payload["mode"] == "seed":
            home.mkdir()
            (home / "profiles.json").write_text(json.dumps(fixture["profiles"]), encoding="utf-8")
            (home / "vault.json").write_text("2", encoding="utf-8")
            for name, data in fixture["opaque_files"].items():
                (home / name).parent.mkdir(parents=True, exist_ok=True)
                (home / name).write_bytes(data.encode())
            for name in fixture["empty_directories"]:
                (home / name).mkdir(parents=True)
        state = [
            (name, (home / name).read_bytes().hex()) for name in ("profiles.json", "vault.json")
        ]
        return {
            "version": "1.0.24" if runtime.name == "wheel" else "1.0.27",
            "vault_version": int((home / "vault.json").read_text()),
            "semantic_sha256": hashlib.sha256(json.dumps(state).encode()).hexdigest(),
            "counts": {"profiles": len(json.loads((home / "profiles.json").read_text()))},
        }

    class FakeDrill:
        root, rescue = tmp_path, tmp_path / "rescue"

        def install(self, package, payload, package_hash):
            calls.append(("install", payload.version))

        def uninstall(self):
            calls.append(("uninstall",))

        def inspect(
            self, row, home, version, environment, secret, vault_version, profiles, new_secret=None
        ):
            calls.append(("inspect", version, vault_version))
            assert int((home / "vault.json").read_text()) == vault_version
            if fault == "wrong-rollback-version" and home.name == "restored-previous":
                raise module.EvidenceError("old-native-refused-v3")
            return {
                "version": version,
                "vault_version": vault_version,
                "profiles": len(profiles),
                "vault_decrypted": True,
            }

        def command(self, executable, arguments, environment, **kw):
            home = Path(environment["ROW_HOME"])
            if arguments[:2] == ["profile", "add"]:
                profiles = json.loads((home / "profiles.json").read_text())
                profiles.append({"name": "current-only"})
                (home / "profiles.json").write_text(json.dumps(profiles), encoding="utf-8")
            elif arguments[:2] == ["vault", "set"]:
                (home / "vault.json").write_text("3", encoding="utf-8")
            elif arguments[:2] == ["workspace", "backup"]:
                target = Path(arguments[arguments.index("--out") + 1])
                snapshots[str(target)] = file_snapshot(home)
                target.write_text(
                    json.dumps({"token": "A" * 64, "fixture": target.name}), encoding="utf-8"
                )
            elif arguments[:2] == ["workspace", "restore"]:
                backup = Path(arguments[arguments.index("--backup") + 1])
                destination = Path(arguments[arguments.index("--destination") + 1])
                if kw.get("expected_success") is False:
                    if fault == "snapshot-mutation":
                        backup.write_bytes(b"mutated encrypted snapshot")
                    if fault == "wrong-negative-reason":
                        return "error: unrelated missing backend"
                    return "error: " + (
                        "restore destination must be a new direct sibling of ROW_HOME"
                        if destination == home
                        else "invalid backup passphrase or corrupted workspace backup"
                    )
                restore_snapshot(destination, snapshots[str(backup)])
                if fault == "omit-plugin-lock":
                    (destination / "plugins/unrecognized/.plugin.lock").unlink()
            return ""

    monkeypatch.setattr(
        module, "state_worker", lambda drill, runtime, home, payload: worker(runtime, home, payload)
    )
    args = (
        FakeDrill(),
        tmp_path / "old.deb",
        tmp_path / "new.deb",
        module.Payload("1.0.24", ()),
        module.Payload("1.0.27", ()),
        "a" * 64,
        "b" * 64,
        tmp_path / "wheel",
        fixture,
        lambda value: calls.append(("phase", value)),
    )
    if fault:
        with pytest.raises(module.EvidenceError):
            module.transition(*args)
    else:
        result = module.transition(*args)
        assert [call[1] for call in calls if call[0] == "install"] == ["1.0.24", "1.0.27", "1.0.24"]
        assert [(call[1], call[2]) for call in calls if call[0] == "inspect"] == [
            ("1.0.24", 2),
            ("1.0.27", 2),
            ("1.0.27", 3),
            ("1.0.27", 3),
            ("1.0.24", 2),
        ]
        assert result["negative_restores"] == {
            "wrong-password": True,
            "tampered": True,
            "in-place": True,
        }
        assert "private-sentinel" not in json.dumps(result)


def test_public_failures_do_not_print_captured_private_text(module, monkeypatch, capsys):
    def refusal(args):
        raise ValueError("synthetic-secret-sentinel captured command text")

    monkeypatch.setattr(module, "run", refusal)
    assert module.main(["run"]) == 1
    assert "synthetic-secret-sentinel" not in capsys.readouterr().err


@pytest.mark.parametrize("fault", ["timeout", "output-bound"])
def test_bounded_command_uncertainty_keeps_owned_handle_and_blocks_followup(
    module, monkeypatch, fault
):
    calls = []

    class FakeChild:
        stdout, stderr = io.BytesIO(b"long fixture"), io.BytesIO(b"")
        stdin = None
        returncode = None

        def wait(self, timeout):
            if fault == "timeout":
                raise module.subprocess.TimeoutExpired("harmless-fake-child", timeout)
            self.returncode = 0
            return 0

    child = FakeChild()
    monkeypatch.setattr(
        module.subprocess, "Popen", lambda *a, **kw: calls.append("create") or child
    )
    monkeypatch.setattr(
        module,
        "load_module",
        lambda *a: SimpleNamespace(
            terminate_owned_process=lambda actual, **kw: calls.append(actual)
        ),
    )
    commands = module.Commands()
    with pytest.raises(module.EvidenceError):
        commands.capture(
            ["never-executed-fixture"], timeout=0.01, limit=2 if fault == "output-bound" else 100
        )
    assert calls == ["create", child]
    assert commands.uncertain is True
    assert commands.calls[-1]["process_tree_cleanup"] == "not-proven"
    with pytest.raises(module.EvidenceError, match="lifetime-uncertain"):
        commands.capture(["never-executed-followup"])
    assert calls == ["create", child]


def candidate_fixture(module, tmp_path, monkeypatch, arch=None):
    arch = module.X64 if arch is None else arch
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    source = {"head": "a" * 40, "tree": "b" * 40, "checkout_bytes_sha256": "c" * 64}
    paths = module.input_paths(arch)
    for path in paths.values():
        if path == Path(module.__file__):
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"harmless fixture input")
    paths["pip_inspect"].write_text(
        json.dumps({"installed": [{"metadata": {"name": "fixture"}}]}), encoding="utf-8"
    )
    archives = [
        {
            "path": "build/native/linux/pyinstaller-dist/row",
            "artifact_sha256": module.digest(paths["original_row"]),
            "toc": [{"name": "fixture", "type": "s"}],
        }
    ]
    paths["archives"].write_text(json.dumps(archives), encoding="utf-8")
    paths["binding"].write_text(
        json.dumps({"status": "complete", "fixture": True}), encoding="utf-8"
    )
    assets = []
    for name in module.native_asset_names("1.0.27", arch)[:4]:
        path = tmp_path / "native-dist/linux" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"harmless-data:" + name.encode())
        assets.append(
            {
                "path": path.relative_to(tmp_path).as_posix(),
                "size": path.stat().st_size,
                "sha256": module.digest(path),
            }
        )
    manifest_path = (
        tmp_path
        / f"native-dist/linux/remote-ops-workspace-v1.0.27-{arch.proof_target}-native-manifest.json"
    )
    manifest_path.write_text(
        json.dumps(
            [
                {"file": row["path"], "size_bytes": row["size"], "sha256": row["sha256"]}
                for row in assets
            ]
        ),
        encoding="utf-8",
    )
    assets.append(
        {
            "path": manifest_path.relative_to(tmp_path).as_posix(),
            "size": manifest_path.stat().st_size,
            "sha256": module.digest(manifest_path),
        }
    )
    checksums = (
        tmp_path
        / f"native-dist/linux/remote-ops-workspace-v1.0.27-{arch.proof_target}-native-SHA256SUMS.txt"
    )
    checksums.write_text(
        "".join(row["sha256"] + "  " + Path(row["path"]).name + "\n" for row in assets),
        encoding="ascii",
    )
    assets.append(
        {
            "path": checksums.relative_to(tmp_path).as_posix(),
            "size": checksums.stat().st_size,
            "sha256": module.digest(checksums),
        }
    )
    finish = {
        "source": source,
        "source_unchanged": True,
        "target": arch.proof_target,
        "run_id": "123",
        "run_attempt": "1",
        "native_build_outcome": "success",
        "native_smoke_outcome": "success",
        "native_pyinstaller_inventory_complete": True,
        "installed_project_sources_match_checkout": True,
        "pip_inspect_returncode": 0,
        "pip_inspect_json_valid": True,
        "native_executable_byte_binding": {
            "status": "bound",
            "report_path": paths["binding"].relative_to(tmp_path).as_posix(),
            "report_sha256": module.digest(paths["binding"]),
        },
        "pyinstaller_archive_inventory_sha256": module.digest(paths["archives"]),
        "pip_inspect_sha256": module.digest(paths["pip_inspect"]),
        "pip_inspect_stderr_sha256": module.digest(paths["pip_stderr"]),
        "assets": assets,
        "native_packaged_launchers": [
            {
                "path": paths["original_launcher"].relative_to(tmp_path).as_posix(),
                "sha256": module.digest(paths["original_launcher"]),
            }
        ],
    }
    checks = []

    def archive_inventory(path):
        checks.append(("fresh-carchive", path))
        return {**archives[0], "artifact_sha256": module.digest(path)}

    def byte_binding(report, *a):
        checks.append(("per-probe-binding",))
        assert report["status"] == "complete"
        assert a[1] == arch.proof_target

    verifier = SimpleNamespace(
        fingerprint=lambda: source,
        archive_inventory=archive_inventory,
        validate_posix_byte_binding=byte_binding,
    )
    monkeypatch.setattr(module, "load_module", lambda *a: verifier)
    monkeypatch.setattr(module, "checkout_fingerprint", lambda *a: source)
    monkeypatch.setattr(module, "git_output", lambda *a: "")
    return paths, finish, checks


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "wrong-head",
        "wrong-tree",
        "wrong-checkout",
        "wrong-run",
        "bad-build",
        "bad-smoke",
        "bad-inventory",
        "bad-pip-exit",
        "bad-pip-json",
        "wrong-binding",
        "changed-original",
        "changed-launcher",
        "changed-asset",
        "wrong-asset-path",
        "malformed-pip",
    ],
)
def test_candidate_finish_fresh_carchive_binding_assets_fail_closed(
    module, tmp_path, monkeypatch, fault
):
    paths, finish, checks = candidate_fixture(module, tmp_path, monkeypatch)
    if fault in {"wrong-head", "wrong-tree", "wrong-checkout"}:
        # verifier's fingerprint has its own copy so mutation cannot pass both.
        finish["source"] = dict(finish["source"])
        key = {
            "wrong-head": "head",
            "wrong-tree": "tree",
            "wrong-checkout": "checkout_bytes_sha256",
        }[fault]
        finish["source"][key] = "d" * len(finish["source"][key])
    elif fault == "wrong-run":
        finish["run_id"] = "999"
    elif fault in {"bad-build", "bad-smoke"}:
        finish["native_build_outcome" if fault == "bad-build" else "native_smoke_outcome"] = (
            "failure"
        )
    elif fault == "bad-inventory":
        finish["native_pyinstaller_inventory_complete"] = False
    elif fault == "bad-pip-exit":
        finish["pip_inspect_returncode"] = False
    elif fault == "bad-pip-json":
        finish["pip_inspect_json_valid"] = False
    elif fault == "wrong-binding":
        finish["native_executable_byte_binding"]["report_sha256"] = "d" * 64
    elif fault in {"changed-original", "changed-launcher"}:
        paths["original_row" if fault == "changed-original" else "original_launcher"].write_bytes(
            b"changed ignored build bytes"
        )
    elif fault == "changed-asset":
        (tmp_path / finish["assets"][0]["path"]).write_bytes(b"changed candidate package")
    elif fault == "wrong-asset-path":
        finish["assets"][0]["path"] = "elsewhere/" + Path(finish["assets"][0]["path"]).name
    elif fault == "malformed-pip":
        paths["pip_inspect"].write_text(json.dumps({"installed": "not a list"}), encoding="utf-8")
        finish["pip_inspect_sha256"] = module.digest(paths["pip_inspect"])
    paths["finish"].write_text(json.dumps(finish), encoding="utf-8")
    if fault:
        with pytest.raises(module.EvidenceError):
            module.candidate_assets(SimpleNamespace(), "a" * 40, "1.0.27")
    else:
        assets, actual, row_sha = module.candidate_assets(SimpleNamespace(), "a" * 40, "1.0.27")
        assert len(assets) == 6 and actual == finish
        assert row_sha == module.digest(paths["original_row"])
        assert checks == [("fresh-carchive", paths["original_row"]), ("per-probe-binding",)]


@pytest.mark.parametrize("fault", [
    None, "wrong-finish-target", "wrong-package", "changed-candidate", "changed-previous", "changed-finish",
    "missing-installed-launcher", "different-installed-launcher",
])
def test_arm64_managed_candidate_binds_both_proofs_without_host_installation(module, tmp_path, monkeypatch, fault):
    import sys

    arch = module.ARM64
    sha = "a" * 40
    paths, finish, checks = candidate_fixture(module, tmp_path, monkeypatch, arch)
    if fault == "wrong-finish-target":
        finish["target"] = "linux-x86_64"
    if fault == "wrong-package":
        finish["assets"][0]["path"] = finish["assets"][0]["path"].replace("arm64", "amd64")
    paths["finish"].write_text(json.dumps(finish))
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.0.27"\n')
    monkeypatch.setitem(sys.modules, "tomllib", SimpleNamespace(loads=lambda _: {"project": {"version": "1.0.27"}}))
    monkeypatch.setitem(sys.modules, "truststore", SimpleNamespace(inject_into_ssl=lambda: None))
    gates = []
    monkeypatch.setattr(module, "validate_host_claims", lambda *args: gates.append(args))
    previous = tmp_path / "remote-ops-workspace-v1.0.24-linux-arm64.deb"
    previous.write_bytes(b"prior")
    previous_sha = module.digest(previous)
    candidate = tmp_path / "native-dist/linux/remote-ops-workspace-v1.0.27-linux-arm64.deb"
    pins = {"assets": [{"name": previous.name, "digest": "sha256:" + previous_sha}]}
    monkeypatch.setattr(module, "previous_assets", lambda _temp, _arch: ({previous.name: previous}, pins))
    commands = []

    def capture(argv, **kwargs):
        commands.append(argv)
        assert argv == ["/usr/bin/dpkg-deb", "--field", str(candidate), "Depends"]
        return b"libc6 (>= 2.38)\n"

    monkeypatch.setattr(module, "Commands", lambda: SimpleNamespace(capture=capture))

    def container(_commands, _temp, source, old, new, old_sha, new_sha, **options):
        assert (source, old, new) == (sha, previous, candidate)
        assert (old_sha, new_sha) == (previous_sha, module.digest(candidate))
        assert options == {"arch": arch, "depends": "libc6 (>= 2.38)"}
        if fault == "changed-candidate":
            candidate.write_bytes(b"changed after the drill")
        if fault == "changed-previous":
            previous.write_bytes(b"changed predecessor")
        if fault == "changed-finish":
            paths["finish"].write_text(json.dumps(finish, indent=3))
        applied = {"candidate_launcher_sha256": module.digest(paths["original_row"])}
        if fault == "missing-installed-launcher":
            del applied["candidate_launcher_sha256"]
        elif fault == "different-installed-launcher":
            applied["candidate_launcher_sha256"] = "0" * 64
        return {"target": arch.update_target, "receipts": {"candidate-apply": applied}}

    monkeypatch.setattr(module, "managed_debian_report", container)
    report = paths["binding"].with_name("managed-debian-update.json")
    result = module.main(["managed-candidate", "--arch", "aarch64", "--candidate-source-sha", sha])
    assert gates == [(sha, arch)]
    if fault is None:
        assert result == 0
        assert json.loads(report.read_bytes()) == {
            "target": "linux-arm64", "candidate_finish_sha256": module.digest(paths["finish"]),
            "candidate_byte_binding_sha256": module.digest(paths["binding"]),
            "receipts": {"candidate-apply": {"candidate_launcher_sha256": module.digest(paths["original_row"])}},
        }
        assert len(commands) == 1 and len(checks) == 4
    else:
        assert result == 1 and not report.exists()
        if fault in {"wrong-finish-target", "wrong-package"}:
            assert commands == []


def test_deb_wrong_bytes_prevent_any_package_tool(module, tmp_path):
    package = tmp_path / "data-only.deb"
    package.write_bytes(b"not a native package")
    commands = SimpleNamespace(capture=lambda *a, **kw: pytest.fail("package tool launched"))
    with pytest.raises(module.EvidenceError, match="before-inspection"):
        module.inspect_deb(commands, package, "1.0.24", "0" * 64)


@pytest.mark.parametrize("fault", [None, "missing", "duplicate", "invalid-hash"])
def test_deb_expected_hashes_come_only_from_original_pins_and_finish(module, fault):
    pins = json.loads(module.EXPECTED_PINS)
    row = {
        "path": "native-dist/linux/remote-ops-workspace-v1.0.27-linux-amd64.deb",
        "sha256": "b" * 64,
    }
    finish = {"assets": [row]}
    if fault == "missing":
        finish["assets"] = []
    elif fault == "duplicate":
        finish["assets"].append(dict(row))
    elif fault == "invalid-hash":
        row["sha256"] = "not an artifact digest"
    if fault:
        with pytest.raises(module.EvidenceError, match="bound-deb-digest"):
            module.bound_deb_hashes(pins, finish, "1.0.27")
    else:
        assert module.bound_deb_hashes(pins, finish, "1.0.27") == (
            "d64ef85359085440798b86515c4751e73ef2633a3cd761f93b6d168d4a8456af",
            "b" * 64,
        )


def test_late_zero_exit_is_uncertain_and_not_success(module, monkeypatch):
    calls = []
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock.now))

    class FakeChild:
        stdout, stderr, stdin = io.BytesIO(b""), io.BytesIO(b""), None
        returncode = None

        def wait(self, timeout):
            assert 0 < timeout <= 0.01
            clock.now += 0.03
            self.returncode = 0
            return 0

    child = FakeChild()
    monkeypatch.setattr(module.subprocess, "Popen", lambda *a, **kw: child)
    monkeypatch.setattr(
        module,
        "load_module",
        lambda *a: SimpleNamespace(
            terminate_owned_process=lambda actual, **kw: calls.append(actual)
        ),
    )
    commands = module.Commands()
    with pytest.raises(module.EvidenceError, match="late-completed"):
        commands.capture(["never-executed-fixture"], timeout=0.01)
    assert calls == [child]
    assert commands.uncertain and commands.calls[-1]["leader_exit_confirmed"] is True


def test_second_reader_setup_failure_is_owned_and_uncertain(module, monkeypatch):
    calls = []

    class FakeChild:
        stdout, stderr, stdin = io.BytesIO(b""), io.BytesIO(b""), None
        returncode = None

    child = FakeChild()
    start = module.threading.Thread.start

    def fail_second(thread):
        calls.append("reader-start")
        if calls.count("reader-start") == 2:
            raise RuntimeError("synthetic-reader-setup-failure")
        return start(thread)

    monkeypatch.setattr(module.threading.Thread, "start", fail_second)
    monkeypatch.setattr(module.subprocess, "Popen", lambda *a, **kw: child)
    monkeypatch.setattr(
        module,
        "load_module",
        lambda *a: SimpleNamespace(
            terminate_owned_process=lambda actual, **kw: calls.append(actual)
        ),
    )
    commands = module.Commands()
    with pytest.raises(RuntimeError, match="synthetic-reader"):
        commands.capture(["never-executed-fixture"])
    assert calls == ["reader-start", "reader-start", child]
    assert commands.uncertain and commands.calls[-1]["leader_cleanup_attempted"] is True
    assert commands.calls[-1]["failure_type"] == "RuntimeError"


@pytest.mark.parametrize(
    "key,value",
    [
        ("RUNNER_ENVIRONMENT", "self-hosted"),
        ("GITHUB_REPOSITORY", "foreign/repo"),
        ("RUNNER_OS", "Windows"),
        ("RUNNER_ARCH", "ARM64"),
        ("os_name", "nt"),
        ("sys_platform", "darwin"),
        ("machine", "aarch64"),
        ("implementation", "pypy"),
        ("version_info", (3, 10, 0)),
        ("distro_id", "debian"),
        ("distro_version", "22.04"),
        ("workspace_absolute", False),
        ("workspace_resolved", "wrong-checkout"),
        ("controller_resolved", "untracked-prototype"),
        ("GITHUB_RUN_ID", "0"),
        ("GITHUB_RUN_ATTEMPT", "1\n"),
    ],
)
def test_individual_host_predicates_refuse_pure_data_without_spoofing_run(
    module, key, value, monkeypatch
):
    values = {
        "GITHUB_ACTIONS": "true",
        "RUNNER_ENVIRONMENT": "github-hosted",
        "RUNNER_OS": "Linux",
        "RUNNER_ARCH": "X64",
        "GITHUB_REPOSITORY": module.REPO,
        "os_name": "posix",
        "sys_platform": "linux",
        "machine": "x86_64",
        "implementation": "cpython",
        "version_info": (3, 14, 10),
        "distro_id": "ubuntu",
        "distro_version": "24.04",
        "workspace_absolute": True,
        "workspace_resolved": str(module.ROOT),
        "controller_resolved": str(module.ROOT / "scripts/native_linux_installer_recovery.py"),
        "GITHUB_RUN_ID": "123",
        "GITHUB_RUN_ATTEMPT": "1",
    }
    monkeypatch.setattr(
        module.subprocess, "Popen", lambda *a, **kw: pytest.fail("unexpected launch")
    )
    monkeypatch.setattr(module, "save", lambda *a, **kw: pytest.fail("unexpected mutation"))
    module.validate_host_values(values, "a" * 40)
    arm_host = {**values, "RUNNER_ARCH": "ARM64", "machine": "aarch64"}
    module.validate_host_values(arm_host, "a" * 40, module.ARM64)
    if key in {"RUNNER_ARCH", "machine"}:
        with pytest.raises(module.EvidenceError, match="arm64-required"):
            module.validate_host_values({**arm_host, key: values[key]}, "a" * 40, module.ARM64)
    values[key] = value
    with pytest.raises(module.EvidenceError):
        module.validate_host_values(values, "a" * 40)


def test_worker_uses_bounded_stdin_and_output_without_private_summary_fields(module, tmp_path):
    calls = []
    summary = {
        "version": "1.0.24",
        "semantic_sha256": "a" * 64,
        "vault_version": 2,
        "counts": dict.fromkeys(
            ("profiles", "group_defaults", "layouts", "snippets", "macros", "vault_items"), 1
        ),
    }
    commands = SimpleNamespace(
        capture=lambda args, environment, **kw: (
            calls.append((args, environment, kw)) or json.dumps(summary).encode()
        )
    )
    drill = SimpleNamespace(commands=commands, root=tmp_path)
    payload = {"mode": "seed", "secret": "synthetic-stdin-only-sentinel"}
    assert module.state_worker(drill, tmp_path / "wheel", tmp_path / "home", payload) == summary
    arguments, environment, options = calls[0]
    assert arguments[1:3] == ["-I", "-c"] and options["limit"] == 65536
    assert b"synthetic-stdin-only-sentinel" in options["stdin_payload"]
    assert "synthetic-stdin-only-sentinel" not in json.dumps(arguments)
    assert "GITHUB_TOKEN" not in environment


@pytest.mark.parametrize(
    "path",
    [
        "../outside",
        "/usr/bin/row",
        "plugins/unrecognized/../../outside",
        "./plugins/unrecognized/file",
        "elsewhere/file",
    ],
)
def test_fixture_opaque_paths_cannot_escape_private_plugin_subtree(module, path):
    fixture = {"opaque_files": {path: "never written"}, "empty_directories": []}
    with pytest.raises(module.EvidenceError):
        module.validate_fixture_paths(fixture)


def test_checkout_fingerprint_reads_actual_tracked_bytes_through_bounded_metadata(
    module, tmp_path, monkeypatch
):
    (tmp_path / "first").write_bytes(b"one")
    (tmp_path / "second").write_bytes(b"two")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    calls = []

    def capture(arguments, **options):
        calls.append((arguments, options))
        if "ls-files" in arguments:
            return b"first\0second\0"
        return ("a" * 40 if arguments[-1] == "HEAD" else "b" * 40).encode()

    commands = SimpleNamespace(capture=capture)
    before = module.checkout_fingerprint(commands)
    (tmp_path / "second").write_bytes(b"modified")
    after = module.checkout_fingerprint(commands)
    assert before["head"] == after["head"] and before["tree"] == after["tree"]
    assert before["checkout_bytes_sha256"] != after["checkout_bytes_sha256"]
    assert all(options["timeout"] == 30 for _, options in calls)


@pytest.mark.parametrize(
    "arch,build,smoke,proof,expected",
    [
        ("x86_64", "success", "success", "success", True),
        ("aarch64", "success", "success", "success", False),
        ("x86_64", "failure", "success", "success", False),
        ("x86_64", "success", "failure", "success", False),
        ("x86_64", "success", "success", "failure", False),
        ("aarch64", "failure", "success", "success", False),
        ("aarch64", "success", "failure", "success", False),
        ("aarch64", "success", "success", "failure", False),
    ],
)
def test_workflow_runs_architecture_specific_recovery_after_successful_build_smoke_and_proof(
    module, arch, build, smoke, proof, expected
):
    path = (
        REPO / ".github/workflows/native-candidate-validation.yml"
        if (REPO / "scripts/native_linux_installer_recovery.py").is_file()
        else DRAFT / ".github/workflows/native-candidate-validation.yml"
    )
    text = path.read_text(encoding="utf-8")
    section = text[text.index("  linux-native:") :]
    step = section[
        section.index(
            "      - name: Verify previous Linux DEB native upgrade and recovery"
        ) : section.index("      - name: Retain unreleased candidate proof and artifacts")
    ]
    arm = section.split("      - name: Qualify ARM64 managed Debian upgrade and rollback", 1)[1].split("      - name:", 1)[0]
    values = {
        "matrix.arch": arch,
        "steps.native-build.outcome": build,
        "steps.native-smoke.outcome": smoke,
        "steps.candidate-proof.outcome": proof,
    }
    for body, expected_result in ((step, expected), (arm, arch == "aarch64" and build == smoke == proof == "success")):
        condition = next(line.strip()[len("if: ${{ ") : -len(" }}")]
                         for line in body.splitlines() if line.strip().startswith("if: ${{ "))
        expression = condition.replace("&&", "and")
        for key, value in values.items():
            expression = expression.replace(key, repr(value))
        assert eval(expression, {"__builtins__": {}}, {}) is expected_result
    assert (
        "timeout-minutes: 35" in step and "scripts/native_linux_installer_recovery.py run" in step
    )
    assert "if [[ -f scripts/qualify_managed_debian_update.py ]]; then" in step
    assert "options+=(--qualify-managed-update)" in step
    assert 'CANDIDATE_SOURCE_SHA: ${{ needs.candidate-source.outputs.candidate_sha }}' in arm
    assert 'REQUESTED_SOURCE_SHA: ${{ inputs.source_sha }}' in arm
    assert 'if [[ -n "$REQUESTED_SOURCE_SHA" && ! -f configs/native_linux_arm64_previous_release_pins.json ]]; then' in arm
    assert "python scripts/native_linux_installer_recovery.py managed-candidate" in arm
    assert '--arch aarch64 --candidate-source-sha "$CANDIDATE_SOURCE_SHA"' in arm
    upload = section[
        section.index("      - name: Retain unreleased candidate proof and artifacts") :
    ]
    assert ".tmp/" not in upload and "build/native-smoke/linux-${{ matrix.arch }}/" in upload


@pytest.mark.parametrize(("bundled", "mismatch"), [
    (False, "arm64-positive"), (True, "arm64-positive"), (False, "arm64-runner"),
    (False, "arm64-package"), (False, "arm64-target"), (False, "arm64-stage"), (False, "arm64-rollback"),
    (False, None), (True, None), (False, "digest"), (False, "interruption"),
    (False, "changed-launcher-reason"), (True, "changed-server-manifest-reason"),
    (True, "changed-server-manifest-missing"),
    (False, "automatic-missing"), (False, "automatic-manual-action"), (False, "automatic-digest"),
    (False, "missing-rollback-interruption"), (False, "rollback-exit-code"), (False, "rollback-launcher"),
    (False, "rollback-repeat"), (False, "native-rollback-repeated"), (False, "rollback-plan-schema"),
    (False, "old-schema"), (False, "automatic-schema"),
    (False, "interruption-schema"), (False, "dependency-step-missing"), (False, "dependency-reason"),
    (False, "dependency-digest"), (False, "dependency-journal"), (False, "dependency-previous"),
    (False, "upgrade-plan-schema"), (False, "rollback-conflict-missing"),
    (False, "rollback-conflict-journal"), (False, "rollback-conflict-retry"), (False, "rollback-conflict-digest"),
])
def test_managed_update_drill_binds_inputs_and_runs_offline(module, tmp_path, monkeypatch, bundled, mismatch):
    arch = module.ARM64 if mismatch and mismatch.startswith("arm64-") else module.X64
    previous = tmp_path / "previous.deb"
    candidate = tmp_path / "candidate.deb"
    head = "d" * 40
    calls = []
    depends = "libc6 (>= 2.38), libvncserver1" if bundled else ""
    build_image = "sha256:" + "f" * 64
    monkeypatch.setenv("GITHUB_RUN_ID", "1234")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")

    def capture(argv, **kwargs):
        calls.append(argv)
        if argv[0] == "/usr/bin/git":
            return b"candidate archive"
        if argv[1] == "pull":
            return b"image pull progress"
        if argv[1] == "build":
            assert argv[argv.index("--platform") + 1] == f"linux/{arch.deb}"
            context = Path(argv[-1])
            assert {path.name for path in context.iterdir()} == {"Dockerfile"}
            dockerfile = (context / "Dockerfile").read_text()
            assert f"FROM {module.MANAGED_IMAGE}" in dockerfile
            assert 'satisfy "$ROW_DRILL_DEPENDS"' in dockerfile
            assert f"ROW_DRILL_DEPENDS={depends}" in argv
            Path(argv[argv.index("--iidfile") + 1]).write_text(build_image)
            return b"image build progress"
        steps = {name: {"phase": phase, "exit_code": code} for name, phase, code in (
            ("previous", "authenticated-staged", 0), ("candidate", "authenticated-staged", 0),
            ("failing", "authenticated-staged", 0), ("interrupted", "authenticated-staged", 0),
            ("candidate-apply", "applied", 0), ("explicit-rollback", "rolled-back", 0),
            ("failing-apply", "rolled-back", 1),
            ("interrupted-apply", "applied" if mismatch == "interruption" else "rolled-back", 1),
        )}
        steps["changed-launcher-rollback"] = {
            "phase": "refused", "exit_code": 1,
            "refusal": "unrelated" if mismatch == "changed-launcher-reason"
            else "installed-launcher-digest-refused",
        }
        if bundled and mismatch != "changed-server-manifest-missing":
            steps["changed-server-manifest-rollback"] = {
                "phase": "refused", "exit_code": 1,
                "refusal": "unrelated" if mismatch == "changed-server-manifest-reason"
                else "installed-runtime-payload-refused",
            }
        for name, action, phase, code, package_digest in (
            ("automatic-candidate", "update", "applied", 0, "b" * 64),
            ("automatic-failing", "update", "rolled-back", 1, "f" * 64),
            ("automatic-explicit-rollback", "rollback", "rolled-back", 0, "b" * 64),
        ):
            steps[name] = {"action": action, "phase": phase, "exit_code": code,
                           "previous_sha256": "a" * 64, "candidate_sha256": package_digest}
        steps["candidate-apply"].update(action="update", previous_sha256="a" * 64, candidate_sha256="b" * 64)
        steps["interrupted-apply"].update(action="update", previous_sha256="a" * 64)
        steps["failing-apply"]["candidate_sha256"] = "f" * 64
        steps["candidate-apply"]["previous_launcher_sha256"] = "e" * 64
        rollback = {"action": "rollback", "phase": "rolled-back", "exit_code": 0,
                    "previous_sha256": "a" * 64, "candidate_sha256": "b" * 64,
                    "previous_launcher_sha256": "e" * 64}
        steps["explicit-rollback"] = rollback
        steps["repeated-rollback"] = dict(rollback)
        steps["rollback-interruption"] = {
            **rollback, "phase": "rolling-back", "exit_code": -15,
            "native_rollback_invocations": 2 if mismatch == "native-rollback-repeated" else 1,
        }
        if mismatch == "missing-rollback-interruption":
            del steps["rollback-interruption"]
        if mismatch == "rollback-exit-code":
            steps["rollback-interruption"]["exit_code"] = 0
        if mismatch == "rollback-launcher":
            steps["rollback-interruption"]["previous_launcher_sha256"] = "f" * 64
        if mismatch == "rollback-repeat":
            steps["repeated-rollback"]["architecture"] = "arm64"
        if mismatch == "automatic-missing":
            del steps["automatic-failing"]
        if mismatch == "automatic-manual-action":
            steps["interrupted-apply"]["action"] = "apply"
        if mismatch == "automatic-digest":
            steps["automatic-candidate"]["candidate_sha256"] = "f" * 64
        schemas = {"old-schema": managed_debian_qualification.PREVIOUS_SCHEMA,
                   "automatic-schema": managed_debian_qualification.AUTOMATIC_SCHEMA,
                   "interruption-schema": managed_debian_qualification.INTERRUPTION_SCHEMA,
                   "upgrade-plan-schema": managed_debian_qualification.UPGRADE_PLAN_SCHEMA,
                   "rollback-plan-schema": managed_debian_qualification.ROLLBACK_PLAN_SCHEMA}
        if mismatch in {"old-schema", "automatic-schema"}:
            del steps["rollback-interruption"], steps["repeated-rollback"]
        if mismatch not in schemas or mismatch in {"upgrade-plan-schema", "rollback-plan-schema"}:
            steps["dependency-blocked"] = {"phase": "authenticated-staged", "exit_code": 0}
            if mismatch != "dependency-step-missing":
                steps["dependency-blocked-apply"] = {
                    "action": "apply", "phase": "refused", "exit_code": 1,
                    "refusal": "unrelated" if mismatch == "dependency-reason" else "debian-upgrade-plan-refused",
                    "previous_sha256": "a" * 64,
                    "candidate_sha256": "b" * 64 if mismatch == "dependency-digest" else "0" * 64,
                    "previous_installation_unchanged": mismatch != "dependency-previous",
                    "journal_created": mismatch == "dependency-journal",
                }
        if mismatch not in schemas or mismatch == "rollback-plan-schema":
            if mismatch != "rollback-conflict-missing":
                steps["dependency-blocked-rollback"] = {
                    "phase": "refused", "exit_code": 1, "action": "rollback",
                    "refusal": "debian-rollback-plan-refused", "previous_sha256": "a" * 64,
                    "candidate_sha256": "0" * 64 if mismatch == "rollback-conflict-digest" else "b" * 64,
                    "candidate_installation_unchanged": True, "journal_unchanged": mismatch != "rollback-conflict-journal",
                }
            steps["dependency-blocked-update-retry"] = dict(steps["candidate-apply"])
            if mismatch == "rollback-conflict-retry":
                steps["dependency-blocked-update-retry"]["action"] = "apply"
        if mismatch == "rollback-plan-schema":
            del steps["rollback-interruption"]["native_rollback_invocations"]
        architecture_headers = {}
        if arch == module.ARM64:
            architecture_headers["debian_architecture"] = "amd64" if mismatch == "arm64-package" else "arm64"
            architecture_headers["kernel_machine"] = "x86_64" if mismatch == "arm64-runner" else "aarch64"
            for step in steps.values():
                if step["phase"] == "authenticated-staged":
                    step["selected_target"] = arch.update_target
                elif step["phase"] in ("applied", "rolled-back"):
                    step["architecture"] = arch.deb
            if mismatch == "arm64-stage":
                steps["previous"]["selected_target"] = module.X64.update_target
            if mismatch == "arm64-rollback":
                steps["automatic-explicit-rollback"]["architecture"] = module.X64.deb
        return json.dumps({
            **architecture_headers,
            "schema": schemas.get(mismatch, managed_debian_qualification.SCHEMA),
            "status": "passed", "target": module.TARGET if mismatch == "arm64-target" else arch.update_target,
            "production_acceptance": False, "previous_sha256": "a" * 64,
            "candidate_sha256": "c" * 64 if mismatch == "digest" else "b" * 64,
            "controller_sha256": module.digest(module.ROOT / "scripts/managed_linux_update.py"),
            "download_server_closed_before_apply": True, "workspace_unchanged": True,
            "candidate_has_server_bundle": bundled,
            "receipts": steps,
        }).encode()

    def qualify():
        return module.managed_debian_report(
            SimpleNamespace(capture=capture), tmp_path, head, previous, candidate, "a" * 64, "b" * 64,
            depends=depends, arch=arch,
        )

    if mismatch in (None, "arm64-positive"):
        report = qualify()
        assert report["source_sha"] == head and report["run_attempt"] == "2"
        assert report["source_archive_sha256"] == module.digest(tmp_path / "managed-source.tar")
    else:
        with pytest.raises(module.EvidenceError, match="managed-debian-receipt-binding-mismatch"):
            qualify()
    assert calls[0] == ["/usr/bin/git", "archive", "--format=tar", head]
    assert calls[1] == ["/usr/bin/docker", "pull", "--platform", f"linux/{arch.deb}", module.MANAGED_IMAGE]
    assert [call[1] for call in calls[2:]] == (["build", "run"] if bundled else ["run"])
    docker = calls[-1]
    assert docker[:5] == ["/usr/bin/docker", "run", "--rm", "--network", "none"]
    assert docker[docker.index("--platform") + 1] == f"linux/{arch.deb}"
    assert docker[docker.index("--target") + 1] == arch.update_target
    assert "--pull=never" in docker and (build_image if bundled else module.MANAGED_IMAGE) in docker
    mounts = [docker[index + 1] for index, item in enumerate(docker) if item == "--mount"]
    assert len(mounts) == 4 and all(mount.endswith(",readonly") for mount in mounts)


@pytest.mark.parametrize(
    "depends",
    [
        pytest.param(
            "libaudit1 (>= 1:2.2.1), libbsd0 (>= 0.7.0), libc6 (>= 2.38), libgcrypt20 (>= 1.10.0), "
            "libgl1, libpixman-1-0 (>= 0.30.0), libselinux1 (>= 3.1~), libsystemd0, libunwind8, "
            "libxau6 (>= 1:1.0.9), libxdmcp6, libxfont2 (>= 1:2.0.1), xauth, xserver-common (>= 2:21.1.7-3+deb12u13)",
            id="bookworm",
        ),
        pytest.param(
            "libaudit1 (>= 1:2.2.1), libc6 (>= 2.38), libgl1, libnettle8t64, libpixman-1-0 (>= 0.30.0), "
            "libselinux1 (>= 3.1~), libsystemd0, libunwind8, libxau6 (>= 1:1.0.11), libxdmcp6, "
            "libxfont2 (>= 1:2.0.1), xauth, xserver-common (>= 2:21.1.16-1.3+deb13u4)",
            id="trixie",
        ),
    ],
)
def test_managed_drill_accepts_the_reviewed_debian_xvfb_dependencies(module, depends):
    module.validate_library_dependencies(depends)


@pytest.mark.parametrize("depends", ["curl", "libssl3t64, libc6", "libc6, libc6"])
def test_managed_drill_image_requires_audited_package_relationships(module, tmp_path, depends):
    commands = SimpleNamespace(capture=lambda *_args, **_kwargs: pytest.fail("Docker started"))
    with pytest.raises((ValueError, module.EvidenceError), match="Debian runtime metadata|outside-library-inventory"):
        module.managed_drill_image(commands, tmp_path, depends)


@pytest.mark.parametrize(
    "kind,value,expected",
    [
        ("evidence", "preexisting-or-residual-owned-path", "preexisting-or-residual-owned-path"),
        ("evidence", "package-database-query-malformed", "package-database-query-malformed"),
        ("evidence", "sensitive-sentinel-private-path", "private-fixture-or-evidence-failure"),
        (
            "evidence",
            "/tmp/sensitive-sentinel/private-state",
            "private-fixture-or-evidence-failure",
        ),
        ("evidence", ["sensitive-sentinel"], "private-fixture-or-evidence-failure"),
        ("value", "sensitive-sentinel captured command", "private-fixture-or-evidence-failure"),
    ],
)
def test_public_static_failure_diagnostics_never_publish_unknown_text(
    module, kind, value, expected, monkeypatch, capsys
):
    failure = module.EvidenceError(value) if kind == "evidence" else ValueError(value)

    def refusal(args):
        raise failure

    monkeypatch.setattr(module, "run", refusal)
    monkeypatch.setattr(
        module.subprocess, "Popen", lambda *a, **kw: pytest.fail("unexpected launch")
    )
    monkeypatch.setattr(module, "save", lambda *a, **kw: pytest.fail("unexpected write"))
    assert module.main(["run"]) == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert "failure_code=" + expected + ";" in captured.err
    assert "sensitive-sentinel" not in captured.err
    assert "/tmp/" not in captured.err


def test_public_static_failure_code_sanitizes_authorized_receipt(module, monkeypatch, capsys):
    records = []

    def refusal(args):
        args.authorized = True
        raise module.EvidenceError("sensitive-sentinel private output")

    monkeypatch.setattr(module, "run", refusal)
    monkeypatch.setattr(module, "save", lambda path, record: records.append(record))
    monkeypatch.setattr(
        module.subprocess, "Popen", lambda *a, **kw: pytest.fail("unexpected launch")
    )
    assert module.main(["run"]) == 1
    assert len(records) == 1
    assert records[0]["failure_code"] == "private-fixture-or-evidence-failure"
    assert "sensitive-sentinel" not in json.dumps(records)
    assert "sensitive-sentinel" not in capsys.readouterr().err


def test_public_static_failure_code_rejects_impersonating_string_subclass(
    module, monkeypatch, capsys
):
    allowlisted = "preexisting-or-residual-owned-path"

    class ImpersonatingCode(str):
        def __hash__(self):
            return hash(allowlisted)

        def __eq__(self, other):
            return str(other) == allowlisted

    code = ImpersonatingCode("sensitive-sentinel private diagnostic")
    assert isinstance(code, str) and code in module.PUBLIC_FAILURE_CODES
    records = []

    def refusal(args):
        args.authorized = True
        raise module.EvidenceError(code)

    monkeypatch.setattr(module, "run", refusal)
    monkeypatch.setattr(module, "save", lambda path, record: records.append(record))
    monkeypatch.setattr(
        module.subprocess, "Popen", lambda *a, **kw: pytest.fail("unexpected launch")
    )
    assert module.main(["run"]) == 1
    assert records[0]["failure_code"] == "private-fixture-or-evidence-failure"
    assert "sensitive-sentinel" not in json.dumps(records)
    captured = capsys.readouterr()
    assert "failure_code=private-fixture-or-evidence-failure" in captured.err
    assert "sensitive-sentinel" not in captured.err and not captured.out
