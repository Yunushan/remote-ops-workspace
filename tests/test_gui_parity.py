from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path


def test_gui_parity_checker_passes_current_tree() -> None:
    checker = _load_checker()

    assert checker.main() == 0


def test_gui_parity_checker_json_mode_outputs_report(capsys) -> None:
    checker = _load_checker()

    assert checker.main(["--json"]) == 0
    output = capsys.readouterr().out
    report = checker.json.loads(output)

    assert report["schema_version"] == 1
    assert report["overall"]["current_percent"] == 100.0
    assert report["overall"]["gap_percent"] == 0.0
    assert report["overall"]["dimension_percent"] == 100.0
    assert report["overall"]["dimension_gap_percent"] == 0.0
    assert report["overall"]["reference_dimension_percent"] == 100.0
    assert report["overall"]["reference_dimension_gap_percent"] == 0.0
    assert report["overall"]["reference_visual_percent"] == 100.0
    assert report["overall"]["reference_visual_gap_percent"] == 0.0
    assert report["overall"]["reference_contract_percent"] == 100.0
    assert report["overall"]["reference_contract_gap_percent"] == 0.0
    assert report["overall"]["reference_policy_percent"] == 100.0
    assert report["overall"]["reference_policy_gap_percent"] == 0.0
    assert report["overall"]["live_render_proof_percent"] == 100.0
    assert report["overall"]["live_render_proof_gap_percent"] == 0.0


def test_gui_parity_dimensions_reuse_source_reads_for_one_check(monkeypatch, tmp_path: Path) -> None:
    checker = _load_checker()
    implementation = tmp_path / "implementation.py"
    evidence = tmp_path / "evidence.md"
    implementation.write_text("implementation token", encoding="utf-8")
    evidence.write_text("evidence token", encoding="utf-8")
    preset_data = {
        "requirements": [{
            "id": "shared",
            "source_tokens": {
                "implementation.py": ["implementation token"],
                "evidence.md": ["evidence token"],
            },
        }],
        "dimension_coverage": {"first": ["shared"], "second": ["shared"]},
    }
    reads = []
    read_text = Path.read_text
    checks = []
    check = checker.requirement_satisfied

    def count_check(requirement, **kwargs):
        checks.append(requirement["id"])
        return check(requirement, **kwargs)

    def count_read(path, *args, **kwargs):
        reads.append(path)
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(checker, "ROOT", tmp_path)
    monkeypatch.setattr(Path, "read_text", count_read)
    monkeypatch.setattr(checker, "requirement_satisfied", count_check)

    assert checker.dimension_counts(preset_data, ["first", "second"]) == (2, 2)
    assert reads == [implementation, evidence]
    assert checks == ["shared"]

    evidence.write_text("changed", encoding="utf-8")
    assert checker.dimension_counts(preset_data, ["first", "second"]) == (2, 0)
    assert checks == ["shared", "shared"]
    assert reads == [implementation, evidence, implementation, evidence]


def test_gui_parity_tracks_all_product_style_presets() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    assert set(criteria["presets"]) == checker.PRODUCT_STYLE_PRESETS
    assert criteria["target_percent"] == 100
    assert checker.count_requirements(criteria) >= 78
    for preset_data in criteria["presets"].values():
        assert len(preset_data["reference_views"]) >= 2
        for view in preset_data["reference_views"]:
            assert view["reference_policy"]["approval_scope"] == "user-approved-product-style-reference"
            assert view["reference_policy"]["sanitized"] is True
            assert view["reference_policy"]["synthetic_sample_data"] is True
            assert view["reference_policy"]["no_user_specific_data"] is True
            assert view["reference_policy"]["no_credentials"] is True
            assert view["reference_policy"]["independent_implementation"] is True
            assert view["reference_policy"]["no_proprietary_assets"] is True
            assert view["static_contract"]
            assert view["live_contract"]
            assert view["contract_check"]
            assert set(view["dimension_evidence"]) == set(view["dimensions"])
            for evidence in view["dimension_evidence"].values():
                assert any(evidence.values())
            assert view["live_evidence"]["summary_route"] == view["live_contract"]
            assert view["live_evidence"]["required_route_keys"]
            assert view["live_evidence"]["required_widget_objects"]
            assert view["visual_evidence"]["region_ids"]
            assert view["visual_evidence"]["color_anchor_ids"]
            assert view["visual_evidence"]["line_anchor_ids"]
            assert view["visual_evidence"]["topology_ids"]


def test_gui_parity_requires_multi_file_requirement_evidence() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    assert checker.MIN_EVIDENCE_FILES_PER_REQUIREMENT == 2
    for preset_data in criteria["presets"].values():
        for requirement in preset_data["requirements"]:
            assert len(requirement["source_tokens"]) >= checker.MIN_EVIDENCE_FILES_PER_REQUIREMENT


def test_gui_parity_requires_non_package_requirement_evidence() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    assert checker.PACKAGE_SOURCE_PREFIX == "src/remote_ops_workspace/"
    for preset_data in criteria["presets"].values():
        for requirement in preset_data["requirements"]:
            assert checker.has_non_package_evidence_source(requirement["source_tokens"])


def test_gui_parity_scans_gui_evidence_files_for_user_specific_samples() -> None:
    checker = _load_checker()

    scanned = set(checker.GUI_PRIVACY_EVIDENCE_PATHS)
    assert "configs/gui_visual_metrics.json" in scanned
    assert "docs/GUI_DESIGN.md" in scanned
    assert "docs/VERIFYING.md" in scanned
    assert "scripts/render_gui_design_previews.py" in scanned
    assert "scripts/check_real_gui_render.py" in scanned
    assert "scripts/check_real_gui_render_artifact.py" in scanned
    assert "scripts/check_gui_visual_metrics.py" in scanned
    assert "scripts/verify.py" in scanned


def test_gui_parity_requires_strict_live_render_proof_contract() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    workflow = checker.CI_WORKFLOW_PATH.read_text(encoding="utf-8")

    assert checker.check_live_render_proof_contract(criteria) == []

    broken_workflow = workflow.replace(
        "python scripts/check_real_gui_render.py --require-pyqt6 --timeout-seconds 240 --out-dir artifacts/gui-real",
        "python scripts/check_real_gui_render.py --timeout-seconds 240 --out-dir artifacts/gui-real",
    )

    assert any(
        "GUI parity live render proof missing strict bounded PyQt6 live render command" in error
        for error in checker.check_live_render_proof_contract(criteria, workflow_text=broken_workflow)
    )
    broken_report = checker.gui_parity_report(criteria, workflow_text=broken_workflow)
    assert broken_report["overall"]["live_render_proof_percent"] == 0.0
    assert checker.check_parity_target(criteria, workflow_text=broken_workflow)


def test_gui_parity_rejects_filtered_live_render_proof_contract() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    workflow = checker.CI_WORKFLOW_PATH.read_text(encoding="utf-8")
    broken_workflow = workflow.replace(
        "python scripts/check_real_gui_render.py --require-pyqt6 --timeout-seconds 240 --out-dir artifacts/gui-real",
        "python scripts/check_real_gui_render.py --require-pyqt6 --timeout-seconds 240 --preset mobaxterm --out-dir artifacts/gui-real",
    )

    errors = checker.check_live_render_proof_contract(criteria, workflow_text=broken_workflow)

    assert any("must capture all product-style presets without --preset" in error for error in errors)


def test_gui_parity_requires_documented_strict_local_live_render_proof() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    verifier_source = (checker.ROOT / "scripts" / "verify.py").read_text(encoding="utf-8")
    docs = {
        "README.md": (checker.ROOT / "README.md").read_text(encoding="utf-8"),
        "docs/VERIFYING.md": (checker.ROOT / "docs" / "VERIFYING.md").read_text(encoding="utf-8"),
        "docs/GUI_DESIGN.md": (checker.ROOT / "docs" / "GUI_DESIGN.md").read_text(encoding="utf-8"),
    }

    broken_verifier = verifier_source.replace("--require-real-gui", "--missing-real-gui")
    verifier_errors = checker.check_live_render_proof_contract(
        criteria,
        verifier_source=broken_verifier,
    )
    assert any("strict local verifier option" in error for error in verifier_errors)

    docs["docs/VERIFYING.md"] = docs["docs/VERIFYING.md"].replace(
        "python scripts/verify.py --require-real-gui",
        "python scripts/verify.py",
    )
    doc_errors = checker.check_live_render_proof_contract(criteria, docs=docs)
    assert any("docs missing docs/VERIFYING.md" in error for error in doc_errors)


def test_gui_parity_rejects_user_specific_tokens_in_gui_evidence_files(monkeypatch, tmp_path: Path) -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    bad_file = tmp_path / "bad-gui-evidence.txt"
    bad_file.write_text(f"sample host: {'yu' + 'nus'}\n", encoding="utf-8")
    monkeypatch.setattr(checker, "GUI_PRIVACY_EVIDENCE_PATHS", (bad_file,))

    errors = checker.check_no_user_specific_samples(criteria)

    assert errors == [
        f"{checker.display(bad_file)} must not include user-specific sample token: yunus"
    ]


def test_gui_parity_rejects_unsanitized_reference_view_policy() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    broken = checker.json.loads(checker.json.dumps(criteria))
    broken["presets"]["termius"]["reference_views"][0]["reference_policy"]["no_user_specific_data"] = False

    errors = checker.check_reference_view_coverage(broken)
    report = checker.gui_parity_report(broken)
    termius = next(row for row in report["presets"] if row["preset_id"] == "termius")

    assert errors == [
        "termius.hosts-vault-reference reference_policy no_user_specific_data must be true"
    ]
    assert termius["reference_policy_percent"] < 100.0
    assert checker.check_parity_target(broken)


def test_gui_parity_rejects_single_file_requirement_evidence() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    broken = checker.json.loads(checker.json.dumps(criteria))
    broken["presets"]["securecrt"]["requirements"][0]["source_tokens"] = {
        "src/remote_ops_workspace/gui_designs.py": ["id=\"securecrt\""],
    }

    assert checker.check_criteria_shape(broken)
    assert not checker.requirement_satisfied(broken["presets"]["securecrt"]["requirements"][0])


def test_gui_parity_rejects_package_only_requirement_evidence() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    broken = checker.json.loads(checker.json.dumps(criteria))
    broken["presets"]["securecrt"]["requirements"][0]["source_tokens"] = {
        "src/remote_ops_workspace/gui_designs.py": ["id=\"securecrt\""],
        "src/remote_ops_workspace/gui.py": ["productWorkspaceSurface"],
    }

    assert checker.check_criteria_shape(broken)
    assert not checker.requirement_satisfied(broken["presets"]["securecrt"]["requirements"][0])


def test_gui_parity_tracks_required_objective_dimensions() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    report = checker.gui_parity_report(criteria)
    required_dimensions = [
        "layout",
        "navigation",
        "panes",
        "tabs",
        "sidebars",
        "toolbars",
        "session_trees",
        "connected_session_behavior",
        "file_monitoring_panels",
        "status_bars",
        "density",
        "spacing",
        "interaction_states",
    ]

    assert criteria["required_dimensions"] == required_dimensions
    assert report["required_dimensions"] == required_dimensions
    assert report["overall"]["dimensions_met"] == report["overall"]["dimension_count"]
    assert report["overall"]["dimension_count"] == len(required_dimensions) * len(checker.PRODUCT_STYLE_PRESETS)
    assert report["overall"]["reference_dimensions_met"] == report["overall"]["reference_dimension_count"]
    assert report["overall"]["reference_dimension_count"] == len(required_dimensions) * len(checker.PRODUCT_STYLE_PRESETS)
    assert report["overall"]["reference_visual_met"] == report["overall"]["reference_visual_count"]
    assert report["overall"]["reference_visual_count"] == 2 * len(checker.PRODUCT_STYLE_PRESETS)
    assert report["overall"]["reference_contract_met"] == report["overall"]["reference_contract_count"]
    assert report["overall"]["reference_contract_count"] == 2 * len(checker.PRODUCT_STYLE_PRESETS)
    assert report["overall"]["reference_policy_met"] == report["overall"]["reference_policy_count"]
    assert report["overall"]["reference_policy_count"] == 2 * len(checker.PRODUCT_STYLE_PRESETS)
    assert report["overall"]["live_render_proof_met"] == report["overall"]["live_render_proof_count"]
    assert report["overall"]["live_render_proof_count"] == len(checker.PRODUCT_STYLE_PRESETS)
    for preset_data in criteria["presets"].values():
        assert set(preset_data["dimension_coverage"]) == set(required_dimensions)
        covered = {
            dimension
            for view in preset_data["reference_views"]
            for dimension in view["dimensions"]
        }
        assert covered == set(required_dimensions)
        for view in preset_data["reference_views"]:
            assert set(view["dimension_evidence"]) == set(view["dimensions"])
    for row in report["presets"]:
        assert row["dimension_percent"] == row["target_percent"]
        assert row["dimension_gap_percent"] == 0.0
        assert row["dimensions_met"] == row["dimension_count"] == len(required_dimensions)
        assert row["reference_dimension_percent"] == row["target_percent"]
        assert row["reference_dimension_gap_percent"] == 0.0
        assert row["reference_dimensions_met"] == row["reference_dimension_count"] == len(required_dimensions)
        assert row["reference_visual_percent"] == row["target_percent"]
        assert row["reference_visual_gap_percent"] == 0.0
        assert row["reference_visual_met"] == row["reference_visual_count"] == 2
        assert row["reference_contract_percent"] == row["target_percent"]
        assert row["reference_contract_gap_percent"] == 0.0
        assert row["reference_contract_met"] == row["reference_contract_count"] == 2
        assert row["reference_policy_percent"] == row["target_percent"]
        assert row["reference_policy_gap_percent"] == 0.0
        assert row["reference_policy_met"] == row["reference_policy_count"] == 2
        assert row["live_render_proof_percent"] == row["target_percent"]
        assert row["live_render_proof_gap_percent"] == 0.0
        assert row["live_render_proof_met"] == row["live_render_proof_count"] == 1


def test_gui_parity_rejects_incomplete_reference_view_dimension_coverage() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    broken = checker.json.loads(checker.json.dumps(criteria))
    broken["presets"]["termius"]["reference_views"][0]["dimensions"] = ["layout"]

    errors = checker.check_reference_view_coverage(broken)
    report = checker.gui_parity_report(broken)
    termius = next(row for row in report["presets"] if row["preset_id"] == "termius")

    assert any("termius reference_views missing dimensions" in error for error in errors)
    assert termius["reference_dimension_percent"] < 100.0
    assert checker.check_parity_target(broken)


def test_gui_parity_rejects_unbound_reference_view_dimension_evidence() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    broken = checker.json.loads(checker.json.dumps(criteria))
    broken["presets"]["mremoteng"]["reference_views"][0]["dimension_evidence"]["session_trees"][
        "region_ids"
    ].append("missing-region")

    errors = checker.check_reference_view_coverage(broken)
    report = checker.gui_parity_report(broken)
    mremoteng = next(row for row in report["presets"] if row["preset_id"] == "mremoteng")

    assert any(
        "mremoteng.connection-tree-reference dimension_evidence "
        "session_trees.region_ids references unclaimed evidence" in error
        for error in errors
    )
    assert mremoteng["reference_dimension_percent"] < 100.0
    assert checker.check_parity_target(broken)


def test_gui_parity_rejects_unmeasured_reference_view_visual_evidence() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    broken = checker.json.loads(checker.json.dumps(criteria))
    broken["presets"]["remmina"]["reference_views"][0]["visual_evidence"]["region_ids"].append(
        "missing-region"
    )

    errors = checker.check_reference_view_coverage(broken)
    report = checker.gui_parity_report(broken)
    remmina = next(row for row in report["presets"] if row["preset_id"] == "remmina")

    assert any("remmina.profile-list-reference visual_evidence region_ids" in error for error in errors)
    assert remmina["reference_visual_percent"] < 100.0
    assert checker.check_parity_target(broken)


def test_gui_parity_rejects_mismatched_reference_view_static_metric_image() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    broken = checker.json.loads(checker.json.dumps(criteria))
    broken["presets"]["mremoteng"]["reference_views"][0]["static_preview"] = (
        "artifacts/gui-design-previews/securecrt.png"
    )

    errors = checker.check_reference_view_coverage(broken)
    report = checker.gui_parity_report(broken)
    mremoteng = next(row for row in report["presets"] if row["preset_id"] == "mremoteng")

    assert any(
        "mremoteng.connection-tree-reference visual_evidence static_preview securecrt.png "
        "must match metrics image mremoteng.png" in error
        for error in errors
    )
    assert mremoteng["reference_visual_percent"] < 100.0
    assert checker.check_parity_target(broken)


def test_gui_parity_rejects_unbound_reference_view_contract_evidence() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    broken = checker.json.loads(checker.json.dumps(criteria))
    broken["presets"]["securecrt"]["reference_views"][0]["static_contract"] = "missing_route"

    errors = checker.check_reference_view_coverage(broken)
    report = checker.gui_parity_report(broken)
    securecrt = next(row for row in report["presets"] if row["preset_id"] == "securecrt")

    assert any("securecrt.session-manager-reference static_contract missing" in error for error in errors)
    assert securecrt["reference_contract_percent"] < 100.0
    assert checker.check_parity_target(broken)


def test_gui_parity_rejects_unbound_reference_view_live_widget_evidence() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    broken = checker.json.loads(checker.json.dumps(criteria))
    broken["presets"]["mobaxterm"]["reference_views"][1]["live_evidence"]["required_widget_objects"].append(
        "missingWidget"
    )

    errors = checker.check_reference_view_coverage(broken)
    report = checker.gui_parity_report(broken)
    moba = next(row for row in report["presets"] if row["preset_id"] == "mobaxterm")

    assert any(
        "mobaxterm.connected-session-reference live_evidence required_widget_objects" in error
        for error in errors
    )
    assert moba["reference_contract_percent"] < 100.0
    assert checker.check_parity_target(broken)


def test_gui_parity_reference_views_point_to_static_preview_artifacts() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    manifest = checker.load_json(checker.PREVIEW_MANIFEST_PATH)
    live_contract_source = (checker.ROOT / "scripts" / "check_real_gui_render.py").read_text(encoding="utf-8")
    live_summaries = checker.load_live_contract_summaries()
    for preset_id, preset_data in criteria["presets"].items():
        preset_entry = checker.preview_manifest_entry(manifest, preset_id)
        assert preset_entry is not None
        live_summary = live_summaries[preset_id]
        for view in preset_data["reference_views"]:
            assert view["id"].startswith(f"{preset_id}.")
            assert (checker.ROOT / view["static_preview"]).is_file()
            visual_evidence = view["visual_evidence"]
            manifest_image = checker.reference_view_manifest_image(
                manifest,
                visual_evidence["metrics_collection"],
                visual_evidence["metrics_id"],
            )
            assert manifest_image is not None
            assert Path(view["static_preview"]).name == manifest_image["path"]
            assert isinstance(preset_entry[view["static_contract"]], dict)
            assert preset_entry[view["static_contract"]]
            assert view["live_contract"]
            assert view["live_contract"] in live_contract_source
            assert view["contract_check"] in live_contract_source
            assert view["contract_check"] in live_summary["contract_checks"]
            live_route = live_summary[view["live_contract"]]
            assert live_route
            assert view["live_evidence"]["summary_route"] == view["live_contract"]
            for route_key in view["live_evidence"]["required_route_keys"]:
                assert live_route[route_key]
            live_objects = {
                value
                for key, value in live_route.items()
                if isinstance(key, str) and key.endswith("_object") and isinstance(value, str)
            }
            live_objects.update(live_summary["required_widgets"])
            live_objects.update(live_summary["present_widgets"])
            for widget_object in view["live_evidence"]["required_widget_objects"]:
                assert widget_object in live_objects
            visual_sets = {
                "region_ids": set(view["visual_evidence"]["region_ids"]),
                "color_anchor_ids": set(view["visual_evidence"]["color_anchor_ids"]),
                "line_anchor_ids": set(view["visual_evidence"]["line_anchor_ids"]),
                "topology_ids": set(view["visual_evidence"]["topology_ids"]),
            }
            live_sets = {
                "live_route_keys": set(view["live_evidence"]["required_route_keys"]),
                "live_widget_objects": set(view["live_evidence"]["required_widget_objects"]),
            }
            for dimension, dimension_evidence in view["dimension_evidence"].items():
                assert dimension in view["dimensions"]
                assert any(dimension_evidence.values())
                for key, values in dimension_evidence.items():
                    assert set(values) <= {**visual_sets, **live_sets}[key]
            assert view["visual_evidence"]["metrics_collection"] in {"presets", "state_previews"}
            assert view["visual_evidence"]["metrics_id"]


def test_gui_parity_report_scores_each_product_style_preset() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    report = checker.gui_parity_report(criteria)

    assert report["target_percent"] == 100.0
    assert report["overall"]["current_percent"] == 100.0
    assert report["overall"]["gap_percent"] == 0.0
    assert report["overall"]["dimension_percent"] == 100.0
    assert report["overall"]["dimension_gap_percent"] == 0.0
    assert report["overall"]["reference_contract_percent"] == 100.0
    assert report["overall"]["reference_contract_gap_percent"] == 0.0
    assert report["overall"]["reference_policy_percent"] == 100.0
    assert report["overall"]["reference_policy_gap_percent"] == 0.0
    assert report["overall"]["live_render_proof_percent"] == 100.0
    assert report["overall"]["live_render_proof_gap_percent"] == 0.0
    assert {row["preset_id"] for row in report["presets"]} == checker.PRODUCT_STYLE_PRESETS
    for row in report["presets"]:
        assert row["current_percent"] == row["target_percent"]
        assert row["gap_percent"] == 0.0
        assert row["requirements_met"] == row["requirement_count"]
        assert row["dimension_percent"] == row["target_percent"]
        assert row["dimension_gap_percent"] == 0.0
        assert row["dimensions_met"] == row["dimension_count"]
        assert row["reference_dimension_percent"] == row["target_percent"]
        assert row["reference_dimension_gap_percent"] == 0.0
        assert row["reference_dimensions_met"] == row["reference_dimension_count"]
        assert row["reference_visual_percent"] == row["target_percent"]
        assert row["reference_visual_gap_percent"] == 0.0
        assert row["reference_visual_met"] == row["reference_visual_count"]
        assert row["reference_contract_percent"] == row["target_percent"]
        assert row["reference_contract_gap_percent"] == 0.0
        assert row["reference_contract_met"] == row["reference_contract_count"]
        assert row["reference_policy_percent"] == row["target_percent"]
        assert row["reference_policy_gap_percent"] == 0.0
        assert row["reference_policy_met"] == row["reference_policy_count"]
        assert row["live_render_proof_percent"] == row["target_percent"]
        assert row["live_render_proof_gap_percent"] == 0.0
        assert row["live_render_proof_met"] == row["live_render_proof_count"]


def test_gui_parity_report_fails_when_requirement_evidence_is_missing() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    broken = checker.json.loads(checker.json.dumps(criteria))
    broken["presets"]["securecrt"]["requirements"][0]["source_tokens"] = {
        "missing.py": ["missing-token"],
    }

    report = checker.gui_parity_report(broken)
    securecrt = next(row for row in report["presets"] if row["preset_id"] == "securecrt")

    assert securecrt["current_percent"] < 100.0
    assert securecrt["dimension_percent"] < 100.0
    assert checker.check_parity_target(broken)


def test_gui_parity_mobaxterm_connected_reference_is_explicit() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    moba = criteria["presets"]["mobaxterm"]
    requirement_ids = {item["id"] for item in moba["requirements"]}

    assert "connected-session MobaXterm-style reference screenshot" in moba["reference_basis"][0]
    assert "moba.titlebar-chrome" in requirement_ids
    assert "moba.quick-connect-chrome" in requirement_ids
    assert "moba.quick-connect-suggestions" in requirement_ids
    assert "moba.connected-quick-connect-idle" in requirement_ids
    assert "moba.home-welcome-surface" in requirement_ids
    assert "moba.home-welcome-geometry" in requirement_ids
    assert "moba.connected-left-dock" in requirement_ids
    assert "moba.connected-dock-frame" in requirement_ids
    assert "moba.live-dock-switch" in requirement_ids
    assert "moba.top-menu-chrome" in requirement_ids
    assert "moba.top-menu-geometry" in requirement_ids
    assert "moba.ribbon-pictograms" in requirement_ids
    assert "moba.ribbon-geometry" in requirement_ids
    assert "moba.sftp-glyphs" in requirement_ids
    assert "moba.sftp-dock-chrome" in requirement_ids
    assert "moba.sftp-toolbar-groups" in requirement_ids
    assert "moba.sftp-toolbar-geometry" in requirement_ids
    assert "moba.sftp-toolbar-action-route" in requirement_ids
    assert "moba.sftp-dock-density" in requirement_ids
    assert "moba.sftp-browser-chrome" in requirement_ids
    assert "moba.sftp-browser-geometry" in requirement_ids
    assert "moba.sftp-follow-folder-route" in requirement_ids
    assert "moba.sftp-routed-file-rows" in requirement_ids
    assert "moba.remote-monitoring" in requirement_ids
    assert "moba.remote-monitoring-compact-dock" in requirement_ids
    assert "moba.monitoring-telemetry-route" in requirement_ids
    assert "moba.monitoring-controls" in requirement_ids
    assert "moba.monitoring-control-geometry" in requirement_ids
    assert "moba.remote-monitoring-control-route" in requirement_ids
    assert "moba.follow-terminal-folder-control-route" in requirement_ids
    assert "moba.monitoring-control-live-toggle-route" in requirement_ids
    assert "moba.bottom-telemetry" in requirement_ids
    assert "moba.bottom-telemetry-geometry" in requirement_ids
    assert "moba.bottom-status-chrome" in requirement_ids
    assert "moba.bottom-status-geometry" in requirement_ids
    assert "moba.bottom-edge-controls" in requirement_ids
    assert "moba.connected-session-chrome" in requirement_ids
    assert "moba.connected-session-route" in requirement_ids
    assert "moba.connected-session-actions-route" in requirement_ids
    assert "moba.connected-session-action-menu-route" in requirement_ids
    assert "moba.connected-session-identity-route" in requirement_ids
    assert "moba.connected-tab-chrome" in requirement_ids
    assert "moba.ssh-banner-chrome" in requirement_ids
    assert "moba.ssh-banner-row-geometry" in requirement_ids
    assert "moba.terminal-transcript" in requirement_ids
    assert "moba.terminal-transcript-geometry" in requirement_ids
    assert "moba.rail-section-labels" in requirement_ids
    assert "moba.rail-geometry" in requirement_ids
    assert "moba.reference-line-anchors" in requirement_ids
    assert "moba.reference-topology" in requirement_ids
    assert "moba.connected-tab-chrome" in moba["dimension_coverage"]["tabs"]
    assert "moba.titlebar-chrome" in moba["dimension_coverage"]["layout"]
    assert "moba.titlebar-chrome" in moba["dimension_coverage"]["navigation"]
    assert "moba.titlebar-chrome" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.quick-connect-chrome" in moba["dimension_coverage"]["layout"]
    assert "moba.quick-connect-chrome" in moba["dimension_coverage"]["navigation"]
    assert "moba.quick-connect-chrome" in moba["dimension_coverage"]["sidebars"]
    assert "moba.quick-connect-chrome" in moba["dimension_coverage"]["density"]
    assert "moba.quick-connect-chrome" in moba["dimension_coverage"]["spacing"]
    assert "moba.quick-connect-chrome" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.quick-connect-suggestions" in moba["dimension_coverage"]["layout"]
    assert "moba.quick-connect-suggestions" in moba["dimension_coverage"]["navigation"]
    assert "moba.quick-connect-suggestions" in moba["dimension_coverage"]["sidebars"]
    assert "moba.quick-connect-suggestions" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.quick-connect-suggestions" in moba["dimension_coverage"]["density"]
    assert "moba.quick-connect-suggestions" in moba["dimension_coverage"]["spacing"]
    assert "moba.quick-connect-suggestions" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.connected-quick-connect-idle" in moba["dimension_coverage"]["layout"]
    assert "moba.connected-quick-connect-idle" in moba["dimension_coverage"]["navigation"]
    assert "moba.connected-quick-connect-idle" in moba["dimension_coverage"]["sidebars"]
    assert "moba.connected-quick-connect-idle" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.connected-quick-connect-idle" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.connected-quick-connect-idle" in moba["dimension_coverage"]["density"]
    assert "moba.connected-quick-connect-idle" in moba["dimension_coverage"]["spacing"]
    assert "moba.connected-quick-connect-idle" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.home-welcome-surface" in moba["dimension_coverage"]["layout"]
    assert "moba.home-welcome-surface" in moba["dimension_coverage"]["navigation"]
    assert "moba.home-welcome-surface" in moba["dimension_coverage"]["tabs"]
    assert "moba.home-welcome-surface" in moba["dimension_coverage"]["density"]
    assert "moba.home-welcome-surface" in moba["dimension_coverage"]["spacing"]
    assert "moba.home-welcome-surface" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.home-welcome-geometry" in moba["dimension_coverage"]["layout"]
    assert "moba.home-welcome-geometry" in moba["dimension_coverage"]["navigation"]
    assert "moba.home-welcome-geometry" in moba["dimension_coverage"]["tabs"]
    assert "moba.home-welcome-geometry" in moba["dimension_coverage"]["density"]
    assert "moba.home-welcome-geometry" in moba["dimension_coverage"]["spacing"]
    assert "moba.home-welcome-geometry" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.top-menu-chrome" in moba["dimension_coverage"]["toolbars"]
    assert "moba.top-menu-chrome" in moba["dimension_coverage"]["navigation"]
    assert "moba.top-menu-geometry" in moba["dimension_coverage"]["layout"]
    assert "moba.top-menu-geometry" in moba["dimension_coverage"]["navigation"]
    assert "moba.top-menu-geometry" in moba["dimension_coverage"]["toolbars"]
    assert "moba.top-menu-geometry" in moba["dimension_coverage"]["density"]
    assert "moba.top-menu-geometry" in moba["dimension_coverage"]["spacing"]
    assert "moba.top-menu-geometry" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.ribbon-geometry" in moba["dimension_coverage"]["layout"]
    assert "moba.ribbon-geometry" in moba["dimension_coverage"]["toolbars"]
    assert "moba.ribbon-geometry" in moba["dimension_coverage"]["density"]
    assert "moba.ribbon-geometry" in moba["dimension_coverage"]["spacing"]
    assert "moba.ribbon-geometry" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.bottom-edge-controls" in moba["dimension_coverage"]["navigation"]
    assert "moba.bottom-edge-controls" in moba["dimension_coverage"]["tabs"]
    assert "moba.bottom-edge-controls" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.bottom-edge-controls" in moba["dimension_coverage"]["density"]
    assert "moba.bottom-edge-controls" in moba["dimension_coverage"]["spacing"]
    assert "moba.bottom-edge-controls" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.ssh-banner-chrome" in moba["dimension_coverage"]["panes"]
    assert "moba.ssh-banner-capability-card" in moba["dimension_coverage"]["panes"]
    assert "moba.ssh-banner-capability-card" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.ssh-banner-capability-card" in moba["dimension_coverage"]["density"]
    assert "moba.ssh-banner-capability-card" in moba["dimension_coverage"]["spacing"]
    assert "moba.ssh-banner-capability-card" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.ssh-banner-row-geometry" in moba["dimension_coverage"]["layout"]
    assert "moba.ssh-banner-row-geometry" in moba["dimension_coverage"]["panes"]
    assert "moba.ssh-banner-row-geometry" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.ssh-banner-row-geometry" in moba["dimension_coverage"]["density"]
    assert "moba.ssh-banner-row-geometry" in moba["dimension_coverage"]["spacing"]
    assert "moba.ssh-banner-row-geometry" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.terminal-transcript" in moba["dimension_coverage"]["panes"]
    assert "moba.terminal-transcript" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.terminal-transcript-geometry" in moba["dimension_coverage"]["layout"]
    assert "moba.terminal-transcript-geometry" in moba["dimension_coverage"]["panes"]
    assert "moba.terminal-transcript-geometry" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.terminal-transcript-geometry" in moba["dimension_coverage"]["density"]
    assert "moba.terminal-transcript-geometry" in moba["dimension_coverage"]["spacing"]
    assert "moba.terminal-transcript-geometry" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.sftp-dock-chrome" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.sftp-toolbar-groups" in moba["dimension_coverage"]["toolbars"]
    assert "moba.sftp-toolbar-groups" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.sftp-toolbar-groups" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.sftp-toolbar-geometry" in moba["dimension_coverage"]["toolbars"]
    assert "moba.sftp-toolbar-geometry" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.sftp-toolbar-geometry" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.sftp-toolbar-geometry" in moba["dimension_coverage"]["density"]
    assert "moba.sftp-toolbar-geometry" in moba["dimension_coverage"]["spacing"]
    assert "moba.sftp-toolbar-geometry" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.sftp-toolbar-action-route" in moba["dimension_coverage"]["navigation"]
    assert "moba.sftp-toolbar-action-route" in moba["dimension_coverage"]["toolbars"]
    assert "moba.sftp-toolbar-action-route" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.sftp-toolbar-action-route" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.sftp-toolbar-action-route" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.sftp-dock-density" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.sftp-dock-density" in moba["dimension_coverage"]["density"]
    assert "moba.sftp-dock-density" in moba["dimension_coverage"]["spacing"]
    assert "moba.connected-dock-frame" in moba["dimension_coverage"]["layout"]
    assert "moba.connected-dock-frame" in moba["dimension_coverage"]["panes"]
    assert "moba.connected-dock-frame" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.connected-dock-frame" in moba["dimension_coverage"]["density"]
    assert "moba.connected-dock-frame" in moba["dimension_coverage"]["spacing"]
    assert "moba.sftp-browser-chrome" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.sftp-browser-chrome" in moba["dimension_coverage"]["panes"]
    assert "moba.sftp-browser-geometry" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.sftp-browser-geometry" in moba["dimension_coverage"]["panes"]
    assert "moba.sftp-browser-geometry" in moba["dimension_coverage"]["density"]
    assert "moba.sftp-browser-geometry" in moba["dimension_coverage"]["spacing"]
    assert "moba.sftp-follow-folder-route" in moba["dimension_coverage"]["panes"]
    assert "moba.sftp-follow-folder-route" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.sftp-follow-folder-route" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.sftp-follow-folder-route" in moba["dimension_coverage"]["status_bars"]
    assert "moba.sftp-follow-folder-route" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.sftp-routed-file-rows" in moba["dimension_coverage"]["layout"]
    assert "moba.sftp-routed-file-rows" in moba["dimension_coverage"]["panes"]
    assert "moba.sftp-routed-file-rows" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.sftp-routed-file-rows" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.sftp-routed-file-rows" in moba["dimension_coverage"]["density"]
    assert "moba.sftp-routed-file-rows" in moba["dimension_coverage"]["spacing"]
    assert "moba.sftp-routed-file-rows" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.monitoring-controls" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.monitoring-controls" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.monitoring-controls" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.monitoring-control-geometry" in moba["dimension_coverage"]["layout"]
    assert "moba.monitoring-control-geometry" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.monitoring-control-geometry" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.monitoring-control-geometry" in moba["dimension_coverage"]["density"]
    assert "moba.monitoring-control-geometry" in moba["dimension_coverage"]["spacing"]
    assert "moba.monitoring-control-geometry" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.remote-monitoring-compact-dock" in moba["dimension_coverage"]["layout"]
    assert "moba.remote-monitoring-compact-dock" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.remote-monitoring-compact-dock" in moba["dimension_coverage"]["status_bars"]
    assert "moba.remote-monitoring-compact-dock" in moba["dimension_coverage"]["density"]
    assert "moba.remote-monitoring-compact-dock" in moba["dimension_coverage"]["spacing"]
    assert "moba.remote-monitoring-compact-dock" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.monitoring-telemetry-route" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.monitoring-telemetry-route" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.monitoring-telemetry-route" in moba["dimension_coverage"]["status_bars"]
    assert "moba.monitoring-telemetry-route" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.remote-monitoring-control-route" in moba["dimension_coverage"]["layout"]
    assert "moba.remote-monitoring-control-route" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.remote-monitoring-control-route" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.remote-monitoring-control-route" in moba["dimension_coverage"]["status_bars"]
    assert "moba.remote-monitoring-control-route" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.follow-terminal-folder-control-route" in moba["dimension_coverage"]["layout"]
    assert "moba.follow-terminal-folder-control-route" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.follow-terminal-folder-control-route" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.follow-terminal-folder-control-route" in moba["dimension_coverage"]["status_bars"]
    assert "moba.follow-terminal-folder-control-route" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.monitoring-control-live-toggle-route" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.monitoring-control-live-toggle-route" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.monitoring-control-live-toggle-route" in moba["dimension_coverage"]["status_bars"]
    assert "moba.monitoring-control-live-toggle-route" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.bottom-telemetry-geometry" in moba["dimension_coverage"]["layout"]
    assert "moba.bottom-telemetry-geometry" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.bottom-telemetry-geometry" in moba["dimension_coverage"]["status_bars"]
    assert "moba.bottom-telemetry-geometry" in moba["dimension_coverage"]["density"]
    assert "moba.bottom-telemetry-geometry" in moba["dimension_coverage"]["spacing"]
    assert "moba.bottom-status-chrome" in moba["dimension_coverage"]["status_bars"]
    assert "moba.bottom-status-geometry" in moba["dimension_coverage"]["layout"]
    assert "moba.bottom-status-geometry" in moba["dimension_coverage"]["status_bars"]
    assert "moba.bottom-status-geometry" in moba["dimension_coverage"]["density"]
    assert "moba.bottom-status-geometry" in moba["dimension_coverage"]["spacing"]
    assert "moba.bottom-edge-controls" in moba["dimension_coverage"]["status_bars"]
    assert "moba.rail-section-labels" in moba["dimension_coverage"]["sidebars"]
    assert "moba.rail-geometry" in moba["dimension_coverage"]["layout"]
    assert "moba.rail-geometry" in moba["dimension_coverage"]["navigation"]
    assert "moba.rail-geometry" in moba["dimension_coverage"]["sidebars"]
    assert "moba.rail-geometry" in moba["dimension_coverage"]["density"]
    assert "moba.rail-geometry" in moba["dimension_coverage"]["spacing"]
    assert "moba.rail-geometry" in moba["dimension_coverage"]["interaction_states"]


def test_gui_parity_tracks_reference_line_anchors_for_product_presets() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    expected = {
        "securecrt": "securecrt.reference-line-anchors",
        "termius": "termius.reference-line-anchors",
        "remmina": "remmina.reference-line-anchors",
        "mremoteng": "mremoteng.reference-line-anchors",
    }
    for preset_id, requirement_id in expected.items():
        requirement_ids = {item["id"] for item in criteria["presets"][preset_id]["requirements"]}
        assert requirement_id in requirement_ids


def test_gui_parity_tracks_reference_topology_for_product_presets() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    expected = {
        "mobaxterm": "moba.reference-topology",
        "securecrt": "securecrt.reference-topology",
        "termius": "termius.reference-topology",
        "remmina": "remmina.reference-topology",
        "mremoteng": "mremoteng.reference-topology",
    }
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        assert requirement_id in preset["dimension_coverage"]["layout"]


def test_mobaxterm_static_renderer_uses_drawn_ribbon_pictograms() -> None:
    criteria = _load_checker().load_json(_load_checker().CRITERIA_PATH)
    moba = criteria["presets"]["mobaxterm"]
    requirement_ids = {item["id"] for item in moba["requirements"]}
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    toolbar_source = Path("src/remote_ops_workspace/gui_toolbars.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    assert "moba.ribbon-edge-action-route" in requirement_ids
    for dimension_key in [
        "layout",
        "navigation",
        "toolbars",
        "connected_session_behavior",
        "density",
        "spacing",
        "interaction_states",
    ]:
        assert "moba.ribbon-edge-action-route" in moba["dimension_coverage"][dimension_key]
    assert "def draw_moba_ribbon_icon" in renderer_source
    assert "gui_design_moba_ribbon_actions" in renderer_source
    assert "gui_design_moba_ribbon_edge_actions" in renderer_source
    assert "gui_design_moba_ribbon_edge_action_route" in renderer_source
    assert "moba_ribbon_edge_action_route" in renderer_source
    assert "xserver_dialog_detail" in renderer_source
    assert "gui_design_moba_ribbon_action_geometry_for" in renderer_source
    assert "geometry.separator_x" in renderer_source
    assert "geometry.active_outline_x" in renderer_source
    assert "GuiMobaRibbonEdgeActionRoute" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_RIBBON_EDGE_ACTION_ROUTE" in mobaxterm_design_source
    assert "gui_design_moba_ribbon_edge_action_route" in mobaxterm_design_source
    assert "GuiMobaRibbonActionGeometry" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_RIBBON_ACTION_GEOMETRY" in mobaxterm_design_source
    assert "apply_moba_ribbon_edge_action_route" in toolbar_source
    assert "mobaRibbonEdgeRouteKey" in toolbar_source
    assert "mobaRibbonEdgeRouteHandler" in toolbar_source
    assert "EXPECTED_MOBA_RIBBON_EDGE_ACTION_ROUTE" in checker_source
    assert "ribbon-edge-action-route" in checker_source
    assert "expected_moba_ribbon_edge_action_route" in checker_source
    assert "EXPECTED_MOBA_RIBBON_ACTION_GEOMETRY" in checker_source
    assert "ribbon-geometry" in checker_source
    assert "expected_moba_ribbon_action_geometry" in checker_source
    assert "MobaXterm-style ribbon geometry" in docs_source
    assert "MobaXterm-style ribbon edge action route" in docs_source
    assert "GuiMobaTopMenuItem" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_TOP_MENU_ITEMS" in mobaxterm_design_source
    assert "gui_design_moba_top_menu_items" in renderer_source
    for token in ['"servers"', '"tunneling"', '"xserver"', '"exit"']:
        assert token in renderer_source


def test_mobaxterm_titlebar_chrome_uses_shared_metadata() -> None:
    criteria = _load_checker().load_json(_load_checker().CRITERIA_PATH)
    requirement_ids = {item["id"] for item in criteria["presets"]["mobaxterm"]["requirements"]}
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    chrome_source = Path("src/remote_ops_workspace/gui_window_chrome.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    menu_source = Path("src/remote_ops_workspace/gui_menus.py").read_text(encoding="utf-8")

    assert "moba.top-stack-geometry" in requirement_ids
    assert "moba.top-menu-geometry" in requirement_ids
    assert "GuiMobaTitlebarChrome" in mobaxterm_design_source
    assert "GuiMobaTopStackGeometry" in mobaxterm_design_source
    assert "GuiMobaTopMenuGeometry" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_TITLEBAR_CHROME" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_TOP_STACK_GEOMETRY" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_TOP_MENU_GEOMETRY" in mobaxterm_design_source
    assert "gui_design_moba_titlebar_chrome" in renderer_source
    assert "gui_design_moba_top_stack_geometry" in renderer_source
    assert "gui_design_moba_top_menu_geometry_for" in renderer_source
    assert "geometry.static_x" in renderer_source
    assert "geometry.label_font_size" in renderer_source
    assert "top_stack.ribbon_y" in renderer_source
    assert "top_stack.left_dock_y" in renderer_source
    assert "draw_moba_titlebar_icon" in renderer_source
    assert "draw_moba_titlebar_control" in renderer_source
    assert "apply_moba_titlebar_chrome" in chrome_source
    assert "apply_moba_top_stack_geometry" in chrome_source
    assert "mobaTitlebarTitle" in chrome_source
    assert "mobaTitlebarControlKeys" in chrome_source
    assert "mobaTopStackRibbonHeight" in chrome_source
    assert "mobaTopStackQuickConnectY" in chrome_source
    assert "mobaTopMenuStaticX" in menu_source
    assert "mobaTopMenuLabelFontSize" in menu_source
    assert "EXPECTED_MOBA_TITLEBAR_CHROME" in checker_source
    assert "EXPECTED_MOBA_TOP_STACK_GEOMETRY" in checker_source
    assert "EXPECTED_MOBA_TOP_MENU_GEOMETRY" in checker_source
    assert "expected_moba_titlebar_chrome" in checker_source
    assert "expected_moba_top_stack_geometry" in checker_source
    assert "expected_moba_top_menu_geometry" in checker_source
    assert "top-stack-geometry" in checker_source
    assert "top-menu-geometry" in checker_source


def test_mobaxterm_quick_connect_chrome_uses_shared_metadata() -> None:
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    gui_source = Path("src/remote_ops_workspace/gui_quick_connect.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    assert "GuiMobaQuickConnectChrome" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_QUICK_CONNECT_CHROME" in mobaxterm_design_source
    assert "connected_idle_query" in mobaxterm_design_source
    assert "connected_suggestions_visible" in mobaxterm_design_source
    assert "gui_design_moba_quick_connect_chrome" in renderer_source
    assert "draw_moba_quick_connect_chrome" in renderer_source
    assert "connected_idle_query" in renderer_source
    assert "mobaQuickConnectChrome" in gui_source
    assert "mobaQuickConnectDropdown" in gui_source
    assert "mobaQuickConnectHeight" in gui_source
    assert "set_moba_quick_connect_connected_idle" in gui_source
    assert "mobaQuickConnectConnectedMode" in gui_source
    assert "EXPECTED_MOBA_QUICK_CONNECT_CHROME" in checker_source
    assert "expected_moba_quick_connect_chrome" in checker_source
    assert "expected_moba_connected_quick_connect_idle" in checker_source
    assert "Quick Connect top strip" in docs_source
    assert "connected Quick Connect idle state" in docs_source


def test_mobaxterm_quick_connect_suggestions_use_shared_metadata() -> None:
    criteria = _load_checker().load_json(_load_checker().CRITERIA_PATH)
    requirement = next(
        item
        for item in criteria["presets"]["mobaxterm"]["requirements"]
        if item["id"] == "moba.quick-connect-suggestions"
    )
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    gui_source = Path("src/remote_ops_workspace/gui_quick_connect.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    assert "GuiMobaQuickConnectSuggestionChrome" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_QUICK_CONNECT_SUGGESTION_CHROME" in mobaxterm_design_source
    assert "gui_design_moba_quick_connect_suggestion_chrome" in mobaxterm_design_source
    assert "draw_moba_quick_connect_suggestions" in renderer_source
    assert "quick_connect_candidates" in renderer_source
    assert "quick_connect_suggestions" in gui_source
    assert "mobaQuickConnectSuggestionKinds" in gui_source
    assert "mobaQuickConnectSuggestionDetails" in gui_source
    assert "EXPECTED_MOBA_QUICK_CONNECT_SUGGESTION_CHROME" in checker_source
    assert "quick-connect-suggestions" in checker_source
    assert "expected_moba_quick_connect_suggestion_chrome" in checker_source
    assert "MobaXterm-style Quick Connect suggestion dropdown" in docs_source
    assert "mobaQuickConnectSuggestionKinds" in requirement["source_tokens"]["src/remote_ops_workspace/gui_quick_connect.py"]


def test_mobaxterm_connected_quick_connect_idle_is_tracked() -> None:
    criteria = _load_checker().load_json(_load_checker().CRITERIA_PATH)
    requirement = next(
        item
        for item in criteria["presets"]["mobaxterm"]["requirements"]
        if item["id"] == "moba.connected-quick-connect-idle"
    )
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    gui_source = Path("src/remote_ops_workspace/gui_quick_connect.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    assert "connected_idle_query" in requirement["source_tokens"]["src/remote_ops_workspace/gui_preset_mobaxterm.py"]
    assert "connected_suggestions_visible" in requirement["source_tokens"]["src/remote_ops_workspace/gui_preset_mobaxterm.py"]
    assert "connected_idle_query" in mobaxterm_design_source
    assert "connected_suggestions_visible" in mobaxterm_design_source
    assert "connected_idle_query" in renderer_source
    assert "connected_suggestions_visible" in renderer_source
    assert "set_moba_quick_connect_connected_idle" in gui_source
    assert "mobaQuickConnectConnectedSuggestionVisible" in gui_source
    assert "connected-quick-connect-idle" in checker_source
    assert "expected_moba_connected_quick_connect_idle" in checker_source
    assert "connected Quick Connect idle state" in docs_source


def test_mobaxterm_home_welcome_uses_shared_metadata() -> None:
    gui_source = Path("src/remote_ops_workspace/gui_home.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    preview_checker_source = Path("scripts/check_gui_design_previews.py").read_text(encoding="utf-8")
    visual_checker_source = Path("scripts/check_gui_visual_metrics.py").read_text(encoding="utf-8")
    visual_metrics_source = Path("configs/gui_visual_metrics.json").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    assert "GuiMobaHomeWelcomeChrome" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_HOME_WELCOME_CHROME" in mobaxterm_design_source
    assert "gui_design_moba_home_welcome_chrome" in mobaxterm_design_source
    assert "GuiMobaHomeWelcomeGeometry" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_HOME_WELCOME_GEOMETRY" in mobaxterm_design_source
    assert "gui_design_moba_home_welcome_geometry" in mobaxterm_design_source
    assert "render_mobaxterm_home_preset" in renderer_source
    assert "mobaxterm-home.png" in renderer_source
    assert "state_previews" in renderer_source
    assert "gui_design_moba_home_welcome_geometry" in renderer_source
    assert "geometry.button_y_offset" in renderer_source
    assert "geometry.recent_item_step" in renderer_source
    assert "mobaxterm-home" in preview_checker_source
    assert "check_state_preview_images" in preview_checker_source
    assert "preview_images_by_state_preview" in visual_checker_source
    assert "state_previews" in visual_checker_source
    assert "count_metric_items" in visual_checker_source
    assert "mobaxterm-home" in visual_metrics_source
    assert "home-welcome-surface" in visual_metrics_source
    assert "recent-sessions" in visual_metrics_source
    assert "build_moba_home_welcome" in gui_source
    assert "mobaHomeWelcomeSurface" in gui_source
    assert "mobaRecentSession" in gui_source
    assert "mobaHomeActionStaticWidth" in gui_source
    assert "mobaHomeSearchHeight" in gui_source
    assert "mobaHomeFooterYOffset" in gui_source
    assert "EXPECTED_MOBA_HOME_WELCOME_CHROME" in checker_source
    assert "EXPECTED_MOBA_HOME_WELCOME_GEOMETRY" in checker_source
    assert "check_live_moba_home_welcome" in checker_source
    assert "expected_moba_home_welcome_chrome" in checker_source
    assert "moba-home-welcome-geometry" in checker_source
    assert "expected_moba_home_welcome_geometry" in checker_source
    assert "MobaXterm-style home welcome surface" in docs_source
    assert "MobaXterm-style home welcome geometry" in docs_source


def test_mobaxterm_live_gui_uses_generated_ribbon_icons() -> None:
    gui_source = Path("src/remote_ops_workspace/gui.py").read_text(encoding="utf-8")
    interaction_source = Path("src/remote_ops_workspace/gui_interaction_states.py").read_text(encoding="utf-8")
    toolbar_source = Path("src/remote_ops_workspace/gui_toolbars.py").read_text(encoding="utf-8")
    icon_source = Path("src/remote_ops_workspace/gui_icons.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    menu_source = Path("src/remote_ops_workspace/gui_menus.py").read_text(encoding="utf-8")

    assert "def moba_ribbon_icon" in gui_source
    assert "def draw_moba_ribbon_icon" in icon_source
    assert "gui_design_moba_ribbon_actions" in toolbar_source
    assert "gui_design_moba_top_menu_items" in menu_source
    assert "mobaTopMenuKey" in menu_source
    assert "EXPECTED_MOBA_TOP_MENU_KEYS" in live_checker_source
    assert "mobaIconKey" in interaction_source
    assert "mobaRibbonStaticX" in toolbar_source
    assert "mobaRibbonIconX" in toolbar_source
    assert "mobaRibbonActiveOutlineWidth" in toolbar_source
    assert "mobaRibbonSeparatorBottom" in live_checker_source
    assert "must use a generated ribbon icon" in live_checker_source


def test_mobaxterm_rail_uses_role_based_generated_icons() -> None:
    criteria = _load_checker().load_json(_load_checker().CRITERIA_PATH)
    moba = criteria["presets"]["mobaxterm"]
    requirement = next(item for item in moba["requirements"] if item["id"] == "moba.rail-geometry")
    sidebar_source = Path("src/remote_ops_workspace/gui_sidebar.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    assert "mobaRailRole" in sidebar_source
    assert "mobaRailStaticIconY" in sidebar_source
    assert "mobaRailStaticIconKey" in sidebar_source
    assert "mobaRailButtonHeight" in sidebar_source
    assert "show_moba_sftp_rail" in sidebar_source
    assert '"S\\ne\\ns\\ns\\ni\\no\\nn\\ns"' not in sidebar_source
    assert "GuiMobaRailChrome" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_RAIL_ITEM_GEOMETRY" in mobaxterm_design_source
    assert "rail_icon_key" in mobaxterm_design_source
    assert "draw_moba_rail_icon" in renderer_source
    assert "gui_design_moba_rail_item_geometry_for" in renderer_source
    assert "rail_chrome.static_icon_size" in renderer_source
    assert "EXPECTED_MOBA_RAIL_ROLES" in live_checker_source
    assert "EXPECTED_MOBA_RAIL_CHROME" in live_checker_source
    assert "moba-rail-geometry" in live_checker_source
    assert "expected_moba_rail_item_geometry" in live_checker_source
    assert "must not use stacked text" in live_checker_source
    assert "MobaXterm-style left rail geometry" in docs_source
    assert "mobaRailStaticIconY" in requirement["source_tokens"]["src/remote_ops_workspace/gui_sidebar.py"]


def test_mobaxterm_static_sftp_dock_uses_drawn_glyphs() -> None:
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    tree_source = Path("src/remote_ops_workspace/gui_profile_tree.py").read_text(encoding="utf-8")
    connected_source = Path("src/remote_ops_workspace/gui_connected.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")

    assert "GuiMobaSftpFileRowIcon" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_SFTP_FILE_ROW_ICONS" in mobaxterm_design_source
    assert "draw_moba_sftp_toolbar_icon" in renderer_source
    assert "draw_moba_sftp_file_icon" in renderer_source
    assert "gui_design_moba_sftp_file_row_icon" in renderer_source
    assert "draw_moba_monitor_icon" in renderer_source
    assert "apply_sftp_file_row_icon" in connected_source
    assert "SFTP_ROW_ICON_RENDER_ROLE" in connected_source
    assert "generated-pixmap" in tree_source
    assert "EXPECTED_MOBA_SFTP_FILE_ROW_ICONS" in live_checker_source
    assert "expected_moba_sftp_file_row_icons" in live_checker_source
    assert "sftp-file-row-icons" in live_checker_source
    assert "moba_preview_reference_state" in renderer_source
    assert "moba_connected_tab_chrome_items" in renderer_source
    assert "draw_moba_telemetry_icon" in renderer_source
    assert '"[dir]"' not in renderer_source
    assert '"[file]"' not in renderer_source


def test_mobaxterm_sftp_dock_uses_shared_chrome_metadata() -> None:
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    sidebar_source = Path("src/remote_ops_workspace/gui_sidebar.py").read_text(encoding="utf-8")
    connected_source = Path("src/remote_ops_workspace/gui_connected.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    criteria = _load_checker().load_json(_load_checker().CRITERIA_PATH)
    moba = criteria["presets"]["mobaxterm"]
    connected_frame_requirement = next(
        item for item in moba["requirements"] if item["id"] == "moba.connected-dock-frame"
    )
    toolbar_geometry_requirement = next(
        item for item in moba["requirements"] if item["id"] == "moba.sftp-toolbar-geometry"
    )
    toolbar_route_requirement = next(
        item for item in moba["requirements"] if item["id"] == "moba.sftp-toolbar-action-route"
    )
    browser_geometry_requirement = next(
        item for item in moba["requirements"] if item["id"] == "moba.sftp-browser-geometry"
    )
    follow_route_requirement = next(
        item for item in moba["requirements"] if item["id"] == "moba.sftp-follow-folder-route"
    )
    terminal_folder_route_requirement = next(
        item for item in moba["requirements"] if item["id"] == "moba.sftp-terminal-folder-route"
    )
    routed_rows_requirement = next(
        item for item in moba["requirements"] if item["id"] == "moba.sftp-routed-file-rows"
    )
    state_source = Path("src/remote_ops_workspace/moba_connected.py").read_text(encoding="utf-8")

    assert "GuiMobaSftpDockAction" in mobaxterm_design_source
    assert "GuiMobaSftpToolbarActionGeometry" in mobaxterm_design_source
    assert "GuiMobaSftpToolbarActionRoute" in mobaxterm_design_source
    assert "GuiMobaConnectedDockFrame" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_CONNECTED_DOCK_FRAME" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_SFTP_DOCK_ACTIONS" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_SFTP_TOOLBAR_ACTION_GEOMETRY" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_SFTP_TOOLBAR_ACTION_ROUTE" in mobaxterm_design_source
    assert "gui_design_moba_sftp_toolbar_action_route" in mobaxterm_design_source
    assert "GuiMobaSftpBrowserChrome" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_SFTP_BROWSER_CHROME" in mobaxterm_design_source
    assert "path_text_x" in mobaxterm_design_source
    assert "dropdown_right_offset" in mobaxterm_design_source
    assert "row_modified_x" in mobaxterm_design_source
    assert "geometry_dict" in mobaxterm_design_source
    assert "GuiMobaSftpFileRowIcon" in mobaxterm_design_source
    assert "GuiMobaSftpDockLayout" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_SFTP_DOCK_LAYOUT" in mobaxterm_design_source
    assert "group_key" in mobaxterm_design_source
    assert "separator_after" in mobaxterm_design_source
    assert "GuiMobaMonitoringControl" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_MONITORING_CONTROLS" in mobaxterm_design_source
    assert "GuiMobaSftpFollowFolderRoute" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_SFTP_FOLLOW_FOLDER_ROUTE" in mobaxterm_design_source
    assert "gui_design_moba_sftp_follow_folder_route" in mobaxterm_design_source
    assert "GuiMobaSftpRoutedFileRows" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_SFTP_ROUTED_FILE_ROWS" in mobaxterm_design_source
    assert "gui_design_moba_sftp_routed_file_rows" in mobaxterm_design_source
    assert "MobaSftpTerminalFolderRoute" in state_source
    assert "moba_sftp_terminal_folder_route" in state_source
    assert "terminal-cwd-follow-checkbox-to-sftp-path-and-rows" in state_source
    assert "gui_design_moba_sftp_dock_actions" in renderer_source
    assert "gui_design_moba_connected_dock_frame" in renderer_source
    assert "frame.dock_x" in renderer_source
    assert "frame.dock_width" in renderer_source
    assert "gui_design_moba_sftp_browser_chrome" in renderer_source
    assert "gui_design_moba_sftp_dock_layout" in renderer_source
    assert "density.file_row_height" in renderer_source
    assert "gui_design_moba_sftp_toolbar_action_geometry" in renderer_source
    assert "gui_design_moba_sftp_toolbar_action_route" in renderer_source
    assert "moba_sftp_toolbar_action_route" in renderer_source
    assert "show_moba_sftp_toolbar_action" in renderer_source
    assert "moba_sftp_toolbar_action_route.action_statuses" in renderer_source
    assert "moba_sftp_toolbar_action_route.signal_property" in renderer_source
    assert "mobaSftpToolbarRouteLiveAction" in renderer_source
    assert "geometry.icon_x" in renderer_source
    assert "geometry.separator_x" in renderer_source
    assert "column.static_x" in renderer_source
    assert "chrome.path_text_x" in renderer_source
    assert "chrome.dropdown_right_offset" in renderer_source
    assert "chrome.row_icon_x" in renderer_source
    assert "chrome.row_modified_font_size" in renderer_source
    assert "gui_design_moba_sftp_follow_folder_route" in renderer_source
    assert "moba_sftp_terminal_folder_route" in renderer_source
    assert "folder_route.list_command" in renderer_source
    assert "folder_route.target_path_object" in renderer_source
    assert "gui_design_moba_sftp_routed_file_rows" in renderer_source
    assert "routed_rows.follow_route_key" in renderer_source
    assert "routed_rows.selected_row_kind" in renderer_source
    assert "follow_route.source_control_key" in renderer_source
    assert "follow_route.target_path_object" in renderer_source
    assert "gui_design_moba_monitoring_controls" in renderer_source
    assert "draw_moba_monitoring_control" in renderer_source
    assert "moba_monitoring_metric_text" in renderer_source
    assert "mobaSftpActionKey" in connected_source
    assert "mobaSftpIconKey" in connected_source
    assert "mobaConnectedDockSideWidth" in sidebar_source
    assert "mobaConnectedDockRailWidth" in sidebar_source
    assert "mobaConnectedDockWidth" in sidebar_source
    assert "mobaSftpActionGroupKey" in connected_source
    assert "mobaSftpToolbarRouteKey" in connected_source
    assert "mobaSftpToolbarRouteHandler" in connected_source
    assert "mobaSftpToolbarRouteActionGroups" in connected_source
    assert "mobaSftpToolbarRouteSignal" in connected_source
    assert "mobaSftpToolbarRouteCapturedAction" in connected_source
    assert "mobaSftpToolbarRouteLiveAction" in connected_source
    assert "show_moba_sftp_toolbar_action" in connected_source
    assert "mobaSftpActionStaticX" in connected_source
    assert "mobaSftpActionIconX" in connected_source
    assert "mobaSftpActionSeparatorX" in connected_source
    assert "mobaSftpToolbarSeparator" in connected_source
    assert "mobaSftpPathDropdownMarker" in connected_source
    assert "mobaSftpPathTextX" in connected_source
    assert "mobaSftpDropdownRightOffset" in connected_source
    assert "mobaSftpColumnKeys" in connected_source
    assert "mobaSftpRowHeight" in connected_source
    assert "mobaSftpRowModifiedX" in connected_source
    assert "mobaSftpRowModifiedFontSize" in connected_source
    assert "mobaSftpFollowRouteKey" in connected_source
    assert "mobaSftpFollowRoutePath" in connected_source
    assert "mobaSftpFollowRoutePlan" in connected_source
    assert "mobaSftpTerminalFolderRouteKey" in connected_source
    assert "mobaSftpTerminalFolderRoutePlan" in connected_source
    assert "SFTP_ROW_TERMINAL_FOLDER_ROUTE_KEY_ROLE" in connected_source
    assert "mobaSftpRoutedRowsKey" in connected_source
    assert "SFTP_ROW_ROUTE_KEY_ROLE" in connected_source
    assert "SFTP_ROW_SELECTED_BY_ROUTE_ROLE" in connected_source
    assert "mobaMonitoringFollowEnabled" in connected_source
    assert "mobaSftpMonitoringHeight" in connected_source
    assert "mobaMonitoringMetricKey" in connected_source
    assert "mobaMonitoringControlKey" in connected_source
    assert "mobaMonitoringControlIconKey" in connected_source
    assert "mobaMonitoringControlStaticX" in connected_source
    assert "mobaMonitoringControlIconSize" in connected_source
    assert "mobaMonitoringControlLabelYOffset" in connected_source
    assert "mobaMonitoringControlCheckmarkPoints" in connected_source
    assert "mobaMonitoringControlLiveWidth" in connected_source
    assert "mobaRemoteMonitoringCompact" in connected_source
    assert "EXPECTED_MOBA_SFTP_ACTION_KEYS" in checker_source
    assert "EXPECTED_MOBA_CONNECTED_DOCK_FRAME" in checker_source
    assert "connected-dock-frame" in checker_source
    assert "expected_moba_connected_dock_frame" in checker_source
    assert "EXPECTED_MOBA_SFTP_BROWSER_CHROME" in checker_source
    assert "sftp-browser-geometry" in checker_source
    assert "expected_moba_sftp_browser_geometry" in checker_source
    assert "mobaSftpRowIconYOffset" in checker_source
    assert "EXPECTED_MOBA_SFTP_DOCK_LAYOUT" in checker_source
    assert "EXPECTED_MOBA_SFTP_SEPARATOR_AFTER_KEYS" in checker_source
    assert "EXPECTED_MOBA_SFTP_TOOLBAR_ACTION_ROUTE" in checker_source
    assert "EXPECTED_MOBA_SFTP_TOOLBAR_ACTION_GEOMETRY" in checker_source
    assert "expected_moba_sftp_toolbar_groups" in checker_source
    assert "sftp-toolbar-action-route" in checker_source
    assert "expected_moba_sftp_toolbar_action_route" in checker_source
    assert "check_live_moba_sftp_toolbar_action_route" in checker_source
    assert "check_moba_sftp_toolbar_live_action" in checker_source
    assert "mobaSftpToolbarRouteLiveAction" in checker_source
    assert "expected_moba_sftp_toolbar_action_geometry" in checker_source
    assert "expected_moba_sftp_dock_layout" in checker_source
    assert "EXPECTED_MOBA_MONITORING_METRIC_KEYS" in checker_source
    assert "EXPECTED_MOBA_MONITORING_CONTROL_KEYS" in checker_source
    assert "EXPECTED_MOBA_MONITORING_CONTROL_GEOMETRY" in checker_source
    assert "EXPECTED_MOBA_SFTP_FOLLOW_FOLDER_ROUTE" in checker_source
    assert "sftp-follow-folder-route" in checker_source
    assert "expected_moba_sftp_follow_folder_route" in checker_source
    assert "EXPECTED_MOBA_SFTP_TERMINAL_FOLDER_ROUTE" in checker_source
    assert "sftp-terminal-folder-route" in checker_source
    assert "expected_moba_sftp_terminal_folder_route" in checker_source
    assert "EXPECTED_MOBA_SFTP_ROUTED_FILE_ROWS" in checker_source
    assert "sftp-routed-file-rows" in checker_source
    assert "expected_moba_sftp_routed_file_rows" in checker_source
    assert "MobaXterm-style connected dock frame" in docs_source
    assert "MobaXterm-style SFTP toolbar geometry" in docs_source
    assert "MobaXterm-style SFTP toolbar action route" in docs_source
    assert "MobaXterm-style SFTP browser geometry" in docs_source
    assert "MobaXterm-style SFTP follow-folder route" in docs_source
    assert "MobaXterm-style SFTP terminal-folder route" in docs_source
    assert "MobaXterm-style SFTP routed file rows" in docs_source
    assert (
        "mobaConnectedDockSideWidth"
        in connected_frame_requirement["source_tokens"]["src/remote_ops_workspace/gui_sidebar.py"]
    )
    assert (
        "mobaSftpActionStaticX"
        in toolbar_geometry_requirement["source_tokens"]["src/remote_ops_workspace/gui_connected.py"]
    )
    assert (
        "GuiMobaSftpToolbarActionRoute"
        in toolbar_route_requirement["source_tokens"]["src/remote_ops_workspace/gui_preset_mobaxterm.py"]
    )
    assert (
        "show_moba_sftp_toolbar_action"
        in toolbar_route_requirement["source_tokens"]["src/remote_ops_workspace/gui_connected.py"]
    )
    assert (
        "mobaSftpToolbarRouteLiveAction"
        in toolbar_route_requirement["source_tokens"]["src/remote_ops_workspace/gui_connected.py"]
    )
    assert (
        "check_live_moba_sftp_toolbar_action_route"
        in toolbar_route_requirement["source_tokens"]["scripts/check_real_gui_render.py"]
    )
    assert (
        "mobaSftpPathTextX"
        in browser_geometry_requirement["source_tokens"]["src/remote_ops_workspace/gui_connected.py"]
    )
    assert (
        "mobaSftpFollowRouteKey"
        in follow_route_requirement["source_tokens"]["src/remote_ops_workspace/gui_connected.py"]
    )
    assert (
        "mobaSftpTerminalFolderRouteKey"
        in terminal_folder_route_requirement["source_tokens"]["src/remote_ops_workspace/gui_connected.py"]
    )
    assert (
        "MobaSftpTerminalFolderRoute"
        in terminal_folder_route_requirement["source_tokens"]["src/remote_ops_workspace/moba_connected.py"]
    )
    assert (
        "mobaSftpRoutedRowsKey"
        in routed_rows_requirement["source_tokens"]["src/remote_ops_workspace/gui_connected.py"]
    )


def test_mobaxterm_compact_monitoring_dock_uses_shared_metadata() -> None:
    criteria = _load_checker().load_json(_load_checker().CRITERIA_PATH)
    requirement = next(
        item
        for item in criteria["presets"]["mobaxterm"]["requirements"]
        if item["id"] == "moba.remote-monitoring-compact-dock"
    )
    geometry_requirement = next(
        item
        for item in criteria["presets"]["mobaxterm"]["requirements"]
        if item["id"] == "moba.remote-monitoring-footer-geometry"
    )
    control_geometry_requirement = next(
        item
        for item in criteria["presets"]["mobaxterm"]["requirements"]
        if item["id"] == "moba.monitoring-control-geometry"
    )
    telemetry_route_requirement = next(
        item
        for item in criteria["presets"]["mobaxterm"]["requirements"]
        if item["id"] == "moba.monitoring-telemetry-route"
    )
    remote_control_route_requirement = next(
        item
        for item in criteria["presets"]["mobaxterm"]["requirements"]
        if item["id"] == "moba.remote-monitoring-control-route"
    )
    follow_control_route_requirement = next(
        item
        for item in criteria["presets"]["mobaxterm"]["requirements"]
        if item["id"] == "moba.follow-terminal-folder-control-route"
    )
    live_toggle_route_requirement = next(
        item
        for item in criteria["presets"]["mobaxterm"]["requirements"]
        if item["id"] == "moba.monitoring-control-live-toggle-route"
    )
    assert "moba.follow-terminal-folder-control-route" in criteria["presets"]["mobaxterm"]["dimension_coverage"][
        "layout"
    ]
    assert "moba.follow-terminal-folder-control-route" in criteria["presets"]["mobaxterm"]["dimension_coverage"][
        "connected_session_behavior"
    ]
    assert "moba.follow-terminal-folder-control-route" in criteria["presets"]["mobaxterm"]["dimension_coverage"][
        "file_monitoring_panels"
    ]
    assert "moba.follow-terminal-folder-control-route" in criteria["presets"]["mobaxterm"]["dimension_coverage"][
        "interaction_states"
    ]
    assert "moba.monitoring-control-live-toggle-route" in criteria["presets"]["mobaxterm"]["dimension_coverage"][
        "connected_session_behavior"
    ]
    assert "moba.monitoring-control-live-toggle-route" in criteria["presets"]["mobaxterm"]["dimension_coverage"][
        "file_monitoring_panels"
    ]
    assert "moba.monitoring-control-live-toggle-route" in criteria["presets"]["mobaxterm"]["dimension_coverage"][
        "status_bars"
    ]
    assert "moba.monitoring-control-live-toggle-route" in criteria["presets"]["mobaxterm"]["dimension_coverage"][
        "interaction_states"
    ]
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    connected_source = Path("src/remote_ops_workspace/gui_connected.py").read_text(encoding="utf-8")
    terminal_panel_source = Path("src/remote_ops_workspace/gui_connected_terminal.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    assert "compact" in requirement["description"]
    assert "GuiMobaRemoteMonitoringDockChrome" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_REMOTE_MONITORING_DOCK_CHROME" in mobaxterm_design_source
    assert "GuiMobaMonitoringTelemetryRoute" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_MONITORING_TELEMETRY_ROUTE" in mobaxterm_design_source
    assert "gui_design_moba_monitoring_telemetry_route" in mobaxterm_design_source
    assert "GuiMobaRemoteMonitoringControlRoute" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_REMOTE_MONITORING_CONTROL_ROUTE" in mobaxterm_design_source
    assert "gui_design_moba_remote_monitoring_control_route" in mobaxterm_design_source
    assert "GuiMobaFollowTerminalFolderControlRoute" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_FOLLOW_TERMINAL_FOLDER_CONTROL_ROUTE" in mobaxterm_design_source
    assert "gui_design_moba_follow_terminal_folder_control_route" in mobaxterm_design_source
    assert "GuiMobaMonitoringControlGeometry" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_MONITORING_CONTROL_GEOMETRY" in mobaxterm_design_source
    assert "divider_left_inset" in mobaxterm_design_source
    assert "live_controls_width" in mobaxterm_design_source
    assert "label_y_offset" in mobaxterm_design_source
    assert "checkmark_points" in mobaxterm_design_source
    assert "live_width" in mobaxterm_design_source
    assert "gui_design_moba_remote_monitoring_dock_chrome" in renderer_source
    assert "gui_design_moba_monitoring_telemetry_route" in renderer_source
    assert "moba_remote_monitoring_control_route" in renderer_source
    assert "remote_monitoring_control_route.telemetry_route_key" in renderer_source
    assert "moba_follow_terminal_folder_control_route" in renderer_source
    assert "follow_terminal_folder_control_route.expected_checked" in renderer_source
    assert "gui_design_moba_monitoring_control_geometry_for" in renderer_source
    assert "telemetry_route.visible_dock_metric_keys" in renderer_source
    assert "telemetry_route.telemetry_surface" in renderer_source
    assert "geometry.label_y_offset" in renderer_source
    assert "geometry.checkmark_points" in renderer_source
    assert "visible_metric_keys" in renderer_source
    assert "chrome.static_height" in renderer_source
    assert "chrome.divider_left_inset" in renderer_source
    assert "mobaRemoteMonitoringTelemetrySurface" in connected_source
    assert "mobaRemoteMonitoringCommand" in connected_source
    assert "mobaRemoteMonitoringFollowPlan" in connected_source
    assert "mobaMonitoringControlGeometryKeys" in connected_source
    assert "mobaRemoteMonitoringStaticHeight" in connected_source
    assert "mobaRemoteMonitoringLiveControlsWidth" in connected_source
    assert "apply_remote_monitoring_control_route_properties" in connected_source
    assert "mobaRemoteMonitoringControlRouteKey" in connected_source
    assert "mobaRemoteMonitoringControlCapturedCommand" in connected_source
    assert "apply_follow_terminal_folder_control_route_properties" in connected_source
    assert "mobaFollowTerminalFolderControlRouteKey" in connected_source
    assert "mobaFollowTerminalFolderControlCapturedPlan" in connected_source
    assert "handle_moba_remote_monitoring_toggled" in connected_source
    assert "handle_moba_follow_terminal_folder_toggled" in connected_source
    assert "widget.toggled.connect" in connected_source
    assert "route.live_checked_property" in connected_source
    assert "control_route.live_plan_property" in connected_source
    assert "mobaMonitoringTelemetryRouteKey" in connected_source
    assert "mobaMonitoringTelemetryMetricCellKeys" in connected_source
    assert "mobaMonitoringTelemetryRouted" in terminal_panel_source
    assert "mobaMonitoringControlLabelFontSize" in connected_source
    assert "mobaMonitoringControlCheckYOffset" in connected_source
    assert "EXPECTED_MOBA_REMOTE_MONITORING_DOCK_CHROME" in checker_source
    assert "EXPECTED_MOBA_MONITORING_TELEMETRY_ROUTE" in checker_source
    assert "EXPECTED_MOBA_REMOTE_MONITORING_CONTROL_ROUTE" in checker_source
    assert "EXPECTED_MOBA_FOLLOW_TERMINAL_FOLDER_CONTROL_ROUTE" in checker_source
    assert "expected_moba_remote_monitoring_dock_chrome" in checker_source
    assert "expected_moba_monitoring_telemetry_route" in checker_source
    assert "expected_moba_remote_monitoring_control_route" in checker_source
    assert "expected_moba_follow_terminal_folder_control_route" in checker_source
    assert "expected_moba_monitoring_control_geometry" in checker_source
    assert "monitoring-telemetry-route" in checker_source
    assert "remote-monitoring-control-route" in checker_source
    assert "follow-terminal-folder-control-route" in checker_source
    assert "handle_moba_remote_monitoring_toggled" in checker_source
    assert "handle_moba_follow_terminal_folder_toggled" in checker_source
    assert "toggled state did not update" in checker_source
    assert "mobaFollowTerminalFolderControlLiveChecked" in checker_source
    assert "mobaRemoteMonitoringStaticHeight" in checker_source
    assert "moba-monitoring-control-geometry" in checker_source
    assert "mobaMonitoringControlCheckmarkPoints" in checker_source
    assert "mobaRemoteMonitoringStaticHeight" in checker_source
    assert "mobaRemoteMonitoringCompact" in requirement["source_tokens"]["src/remote_ops_workspace/gui_connected.py"]
    assert "mobaMonitoringControlStaticX" in requirement["source_tokens"]["src/remote_ops_workspace/gui_connected.py"]
    assert "mobaRemoteMonitoringStaticHeight" in geometry_requirement["source_tokens"]["src/remote_ops_workspace/gui_connected.py"]
    assert "chrome.divider_left_inset" in geometry_requirement["source_tokens"]["scripts/render_gui_design_previews.py"]
    assert "mobaMonitoringControlLiveWidth" in control_geometry_requirement["source_tokens"]["src/remote_ops_workspace/gui_connected.py"]
    assert "geometry.checkmark_points" in control_geometry_requirement["source_tokens"]["scripts/render_gui_design_previews.py"]
    assert "mobaMonitoringTelemetryRouteKey" in telemetry_route_requirement["source_tokens"][
        "src/remote_ops_workspace/gui_connected.py"
    ]
    assert "expected_moba_monitoring_telemetry_route" in telemetry_route_requirement["source_tokens"][
        "scripts/check_real_gui_render.py"
    ]
    assert "mobaRemoteMonitoringControlRouteKey" in remote_control_route_requirement["source_tokens"][
        "src/remote_ops_workspace/gui_connected.py"
    ]
    assert "expected_moba_remote_monitoring_control_route" in remote_control_route_requirement["source_tokens"][
        "scripts/check_real_gui_render.py"
    ]
    assert "mobaFollowTerminalFolderControlRouteKey" in follow_control_route_requirement["source_tokens"][
        "src/remote_ops_workspace/gui_connected.py"
    ]
    assert "expected_moba_follow_terminal_folder_control_route" in follow_control_route_requirement["source_tokens"][
        "scripts/check_real_gui_render.py"
    ]
    assert "handle_moba_remote_monitoring_toggled" in live_toggle_route_requirement["source_tokens"][
        "src/remote_ops_workspace/gui_connected.py"
    ]
    assert "widget.toggled.connect" in live_toggle_route_requirement["source_tokens"][
        "src/remote_ops_workspace/gui_connected.py"
    ]
    assert "control_route.live_plan_property" in live_toggle_route_requirement["source_tokens"][
        "src/remote_ops_workspace/gui_connected.py"
    ]
    assert "toggled state did not update" in live_toggle_route_requirement["source_tokens"][
        "scripts/check_real_gui_render.py"
    ]
    assert "MobaXterm-style monitoring telemetry route" in docs_source
    assert "MobaXterm-style remote monitoring control route" in docs_source
    assert "MobaXterm-style follow terminal folder control route" in docs_source
    assert "MobaXterm-style monitoring live toggle route" in docs_source


def test_mobaxterm_static_renderer_uses_connected_tab_chrome_metadata() -> None:
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    state_source = Path("src/remote_ops_workspace/moba_connected.py").read_text(encoding="utf-8")
    sessions_source = Path("src/remote_ops_workspace/gui_moba_sessions.py").read_text(encoding="utf-8")
    tabs_path = "src/remote_ops_workspace/gui_workspace_tabs.py"
    tabs_source = Path(tabs_path).read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    criteria = _load_checker().load_json(_load_checker().CRITERIA_PATH)
    moba = criteria["presets"]["mobaxterm"]
    requirement_ids = {item["id"] for item in moba["requirements"]}
    geometry_requirement = next(
        item for item in moba["requirements"] if item["id"] == "moba.connected-tab-geometry"
    )
    action_route_requirement = next(
        item for item in moba["requirements"] if item["id"] == "moba.connected-session-actions-route"
    )
    action_menu_route_requirement = next(
        item for item in moba["requirements"] if item["id"] == "moba.connected-session-action-menu-route"
    )

    assert "moba_connected_tab_chrome_items" in renderer_source
    assert "draw_moba_connected_tab" in renderer_source
    assert "draw_moba_tab_icon" in renderer_source
    assert "MobaConnectedTabChromeItem" in state_source
    assert "MobaConnectedSessionActionRoute" in state_source
    assert "moba_connected_session_action_route" in state_source
    assert "mobaConnectedSessionTabContextMenu" in state_source
    assert "inactive-session" in state_source
    assert "terminal-key" in state_source
    assert "moba.connected-tab-geometry" in requirement_ids
    assert "moba.connected-session-actions-route" in requirement_ids
    assert "moba.connected-session-action-menu-route" in requirement_ids
    assert "moba.connected-tab-geometry" in moba["dimension_coverage"]["tabs"]
    assert "moba.connected-session-route" in moba["dimension_coverage"]["tabs"]
    assert "moba.connected-session-route" in moba["dimension_coverage"]["panes"]
    assert "moba.connected-session-route" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.connected-session-route" in moba["dimension_coverage"]["file_monitoring_panels"]
    assert "moba.connected-session-route" in moba["dimension_coverage"]["status_bars"]
    assert "moba.connected-session-route" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.connected-session-actions-route" in moba["dimension_coverage"]["navigation"]
    assert "moba.connected-session-actions-route" in moba["dimension_coverage"]["panes"]
    assert "moba.connected-session-actions-route" in moba["dimension_coverage"]["tabs"]
    assert "moba.connected-session-actions-route" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.connected-session-actions-route" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.connected-session-action-menu-route" in moba["dimension_coverage"]["navigation"]
    assert "moba.connected-session-action-menu-route" in moba["dimension_coverage"]["panes"]
    assert "moba.connected-session-action-menu-route" in moba["dimension_coverage"]["tabs"]
    assert "moba.connected-session-action-menu-route" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.connected-session-action-menu-route" in moba["dimension_coverage"]["interaction_states"]
    assert "moba.connected-session-identity-route" in moba["dimension_coverage"]["layout"]
    assert "moba.connected-session-identity-route" in moba["dimension_coverage"]["tabs"]
    assert "moba.connected-session-identity-route" in moba["dimension_coverage"]["connected_session_behavior"]
    assert "moba.connected-session-identity-route" in moba["dimension_coverage"]["status_bars"]
    assert "moba.connected-session-identity-route" in moba["dimension_coverage"]["interaction_states"]
    assert "MobaConnectedTabChromeGeometry" in state_source
    assert "moba_connected_tab_chrome_geometry_for" in renderer_source
    assert "geometry.close_right_offset" in renderer_source
    assert "geometry.gap_after" in renderer_source
    assert "mobaTabStaticWidth" in tabs_source
    assert "mobaTabCloseRightOffset" in tabs_source
    assert "mobaTabChromeGeometryKeys" in tabs_source
    assert "mobaConnectedSessionActionRouteKey" in preset_properties_source
    assert "apply_moba_connected_session_action_route_to_tab" in sessions_source
    assert "build_tab_context_menu" in tabs_source
    assert "apply_session_action_menu_capture" in tabs_source
    assert "session_action_menu_object_name" in tabs_source
    assert "EXPECTED_MOBA_TAB_CHROME_GEOMETRY" in checker_source
    assert "EXPECTED_MOBA_CONNECTED_SESSION_ACTION_ROUTE" in checker_source
    assert "check_live_moba_connected_session_action_route" in checker_source
    assert "connected session action menu" in checker_source
    assert "route.menu_object" in checker_source
    assert "expected_moba_connected_session_action_route" in checker_source
    assert "expected_moba_tab_chrome_geometry" in checker_source
    assert "MobaXterm-style connected tab geometry" in docs_source
    assert "MobaXterm-style connected session action route" in docs_source
    assert "MobaXterm-style connected session action menu route" in docs_source
    assert (
        "mobaTabStaticWidth"
        in geometry_requirement["source_tokens"][tabs_path]
    )
    assert (
        "route.captured_enabled_keys_property"
        in action_route_requirement["source_tokens"]["src/remote_ops_workspace/gui_moba_sessions.py"]
    )
    assert (
        "apply_session_action_menu_capture"
        in action_menu_route_requirement["source_tokens"][tabs_path]
    )
    assert (
        "session_action_menu_object_name"
        in action_menu_route_requirement["source_tokens"][tabs_path]
    )


def test_mobaxterm_static_contract_excludes_obsolete_permanent_edge_surfaces() -> None:
    criteria = _load_checker().load_json(_load_checker().CRITERIA_PATH)
    moba = criteria["presets"]["mobaxterm"]
    requirement_ids = {item["id"] for item in moba["requirements"]}
    obsolete_ids = {
        "moba.session-edge-controls",
        "moba.session-edge-geometry",
        "moba.session-edge-action-route",
        "moba.right-utility-rail",
        "moba.right-utility-rail-chrome",
        "moba.right-utility-action-route",
    }
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    connected_renderer = renderer_source.split("def render_mobaxterm_preset", 1)[1].split(
        "def render_mobaxterm_home_preset", 1
    )[0]
    home_renderer = renderer_source.split("def render_mobaxterm_home_preset", 1)[1].split(
        "def draw_moba_home_rail", 1
    )[0]
    metrics = _load_checker().load_json(Path("configs/gui_visual_metrics.json"))
    region_ids = {item["id"] for item in metrics["presets"]["mobaxterm"]["regions"]}

    assert requirement_ids.isdisjoint(obsolete_ids)
    assert all(set(items).isdisjoint(obsolete_ids) for items in moba["dimension_coverage"].values())
    assert "draw_moba_right_utility_rail(" not in connected_renderer
    assert "draw_moba_session_edge_controls(" not in connected_renderer
    assert "draw_moba_right_utility_rail(" not in home_renderer
    assert "draw_moba_session_edge_controls(" not in home_renderer
    assert {"right-utility-rail", "right-utility-action-stack", "session-edge-controls"}.isdisjoint(
        region_ids
    )
    assert "moba.connected-session-actions-route" in moba["dimension_coverage"]["navigation"]
    assert "moba.connected-session-action-menu-route" in moba["dimension_coverage"]["navigation"]


def test_mobaxterm_ssh_banner_uses_shared_chrome_metadata() -> None:
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    terminal_panel_source = Path("src/remote_ops_workspace/gui_connected_terminal.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")

    assert "GuiMobaSshBannerChrome" in mobaxterm_design_source
    assert "GuiMobaSshBannerRowGeometry" in mobaxterm_design_source
    assert "gui_design_moba_ssh_banner_chrome" in renderer_source
    assert "gui_design_moba_ssh_banner_row_geometry_for" in renderer_source
    assert "draw_centered_text" in renderer_source
    assert "mobaSshBannerTitle" in terminal_panel_source
    assert "mobaSshBannerSubtitle" in terminal_panel_source
    assert "mobaSshBannerSlot" in terminal_panel_source
    assert "mobaSshBannerRowY" in terminal_panel_source
    assert "EXPECTED_MOBA_SSH_BANNER_CHROME" in checker_source
    assert "EXPECTED_MOBA_SSH_BANNER_ROW_GEOMETRY" in checker_source
    assert "expected_moba_ssh_banner_row_geometry" in checker_source


def test_mobaxterm_ssh_banner_capability_card_is_tracked() -> None:
    criteria = json.loads(Path("configs/gui_parity_criteria.json").read_text(encoding="utf-8"))
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    terminal_panel_source = Path("src/remote_ops_workspace/gui_connected_terminal.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    state_source = Path("src/remote_ops_workspace/moba_connected.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    requirement_ids = {item["id"] for item in criteria["presets"]["mobaxterm"]["requirements"]}

    assert "moba.ssh-banner-capability-card" in requirement_ids
    assert "moba.ssh-banner-row-geometry" in requirement_ids
    assert "SshConnectionCapability" in state_source
    assert "capability_rows" in state_source
    assert "footer_links" in state_source
    assert "target_intro" in mobaxterm_design_source
    assert "capability_label_width" in mobaxterm_design_source
    assert "draw_moba_ssh_banner_card" in renderer_source
    assert "state.banner.capability_rows()" in renderer_source
    assert "state.banner.footer_links()" in renderer_source
    assert "mobaSshBannerTargetLine" in terminal_panel_source
    assert "mobaSshBannerCapabilityKey" in terminal_panel_source
    assert "mobaSshBannerFooter" in terminal_panel_source
    assert "EXPECTED_MOBA_SSH_BANNER_CAPABILITY_KEYS" in checker_source
    assert "expected_moba_ssh_banner_capability_card" in checker_source
    assert "MobaXterm-style SSH banner capability card" in docs_source
    assert "MobaXterm-style SSH banner row geometry" in docs_source


def test_mobaxterm_terminal_transcript_uses_shared_connected_state() -> None:
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    terminal_panel_source = Path("src/remote_ops_workspace/gui_connected_terminal.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    state_source = Path("src/remote_ops_workspace/moba_connected.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    assert "MobaTerminalTranscriptLine" in state_source
    assert "build_moba_terminal_transcript" in state_source
    assert "terminal_transcript" in state_source
    assert "GuiMobaTerminalTranscriptRowGeometry" in mobaxterm_design_source
    assert "state.terminal_transcript" in renderer_source
    assert "line.tone" in renderer_source
    assert "gui_design_moba_terminal_transcript_row_geometry_for" in renderer_source
    assert "geometry.font_size" in renderer_source
    assert "apply_terminal_transcript_evidence" in terminal_panel_source
    assert "mobaTerminalTranscriptKeys" in terminal_panel_source
    assert "mobaTerminalTranscriptTones" in terminal_panel_source
    assert "mobaPlainTerminalMode" in terminal_panel_source
    assert "mobaTerminalTranscriptGeometryKeys" in terminal_panel_source
    assert "EXPECTED_MOBA_TERMINAL_TRANSCRIPT_KEYS" in checker_source
    assert "expected_moba_terminal_transcript" in checker_source
    assert "EXPECTED_MOBA_TERMINAL_TRANSCRIPT_ROW_GEOMETRY" in checker_source
    assert "expected_moba_terminal_transcript_row_geometry" in checker_source
    assert "mobaTerminalTranscriptInjected" in checker_source
    assert "MobaXterm-style terminal transcript geometry" in docs_source


def test_mobaxterm_bottom_status_uses_shared_chrome_metadata() -> None:
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    chrome_source = Path("src/remote_ops_workspace/gui_window_chrome.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    assert "GuiMobaStatusBarChrome" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_STATUS_SEGMENTS" in mobaxterm_design_source
    assert "segment_start_right_offset" in mobaxterm_design_source
    assert "marker_right_inset" in mobaxterm_design_source
    assert "gui_design_moba_status_bar_chrome" in renderer_source
    assert "gui_design_moba_status_segments" in renderer_source
    assert "chrome.notice_x" in renderer_source
    assert "chrome.segment_start_right_offset" in renderer_source
    assert "productStatusNotice" in chrome_source
    assert "productStatusMarker" in chrome_source
    assert "productStatusKey" in chrome_source
    assert "mobaStatusNoticeX" in chrome_source
    assert "mobaStatusMarkerRightInset" in chrome_source
    assert "EXPECTED_MOBA_STATUS_KEYS" in checker_source
    assert "EXPECTED_MOBA_STATUS_CHROME" in checker_source
    assert "mobaStatusSegmentStartRightOffset" in checker_source
    assert "expected_moba_status_chrome" in checker_source
    assert "MobaXterm-style bottom status geometry" in docs_source


def test_mobaxterm_bottom_edge_controls_use_shared_metadata() -> None:
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    gui_source = Path("src/remote_ops_workspace/gui.py").read_text(encoding="utf-8")
    chrome_source = Path("src/remote_ops_workspace/gui_window_chrome.py").read_text(encoding="utf-8")
    home_source = Path("src/remote_ops_workspace/gui_home.py").read_text(encoding="utf-8")
    session_tabs_source = Path("src/remote_ops_workspace/gui_session_tabs.py").read_text(encoding="utf-8")
    tabs_source = Path("src/remote_ops_workspace/gui_workspace_tabs.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    assert "GuiMobaBottomEdgeControl" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_BOTTOM_EDGE_CONTROLS" in mobaxterm_design_source
    assert "gui_design_moba_bottom_edge_controls" in renderer_source
    assert "draw_moba_bottom_edge_controls" in renderer_source
    assert "draw_moba_bottom_edge_icon" in renderer_source
    assert "mobaBottomEdgeControls" in chrome_source
    assert "mobaBottomEdgeControl" in chrome_source
    assert 'box.setProperty("designPreset", self.current_design_id())' in home_source
    assert 'home_widget_preset != self.current_design_id()' in tabs_source
    main_window_source = gui_source.split("class MainWindow", 1)[1]
    assert "def moba_utility_icon" in main_window_source
    assert "def create_moba_bottom_edge_controls" in chrome_source
    assert "self.moba_utility_icon(action.icon_key, action.color)" in chrome_source
    assert '"arrow-left"' in main_window_source
    assert '"arrow-right"' in main_window_source
    assert '"close"' in main_window_source
    main_window_bases = main_window_source.split("):", 1)[0]
    assert "SessionTabActions" in main_window_bases
    assert "WorkspaceTabs" in main_window_bases
    assert "WindowChrome" in main_window_bases
    assert "def activate_adjacent_tab" in session_tabs_source
    assert "EXPECTED_MOBA_BOTTOM_EDGE_KEYS" in checker_source
    assert "expected_moba_bottom_edge_controls" in checker_source
    assert "bottom-edge navigation controls" in docs_source


def test_mobaxterm_connected_chrome_uses_shared_target_and_telemetry_state() -> None:
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    sessions_source = Path("src/remote_ops_workspace/gui_moba_sessions.py").read_text(encoding="utf-8")
    connected_source = Path("src/remote_ops_workspace/gui_connected.py").read_text(encoding="utf-8")
    terminal_panel_source = Path("src/remote_ops_workspace/gui_connected_terminal.py").read_text(encoding="utf-8")
    state_source = Path("src/remote_ops_workspace/moba_connected.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    assert "MobaTelemetrySegment" in state_source
    assert "MobaConnectedSessionRoute" in state_source
    assert "moba_connected_session_route" in state_source
    assert "active-tab-to-connected-workspace" in state_source
    assert "MobaConnectedSessionIdentityRoute" in state_source
    assert "moba_connected_session_identity_route" in state_source
    assert "title-tab-banner-terminal-telemetry-identity" in state_source
    assert "MobaTelemetryCellGeometry" in state_source
    assert "moba_connected_profile_label" in state_source
    assert "moba_telemetry_cell_geometry" in state_source
    assert "moba_telemetry_cell_geometry_for" in renderer_source
    assert "moba_connected_session_route" in renderer_source
    assert "connected_route.reference_tab_label" in renderer_source
    assert "connected_route.telemetry_identity_cell_key" in renderer_source
    assert "moba_connected_session_identity_route" in renderer_source
    assert "identity_route.terminal_prompt" in renderer_source
    assert "identity_route.telemetry_target" in renderer_source
    assert "geometry.label_x" in renderer_source
    assert "moba_connected_window_title" in sessions_source
    assert "moba_connected_tab_label" in sessions_source
    assert "mobaConnectedRouteKey" in sessions_source
    assert "mobaConnectedRouteActiveTabLabel" in sessions_source
    assert "mobaConnectedRouteTelemetryBarObject" in sessions_source
    assert "mobaConnectedIdentityRouteKey" in sessions_source
    assert "mobaConnectedIdentityWindowTitle" in sessions_source
    assert "mobaConnectedIdentityTelemetryTarget" in sessions_source
    assert "moba_telemetry_cells" in connected_source
    assert "mobaTelemetryGeometryKeys" in terminal_panel_source
    assert "mobaTelemetryCellStaticX" in terminal_panel_source
    assert "mobaTelemetryLabelX" in terminal_panel_source
    assert "telemetry_icon_pixmap" in terminal_panel_source
    assert "mobaTelemetryIconRender" in terminal_panel_source
    assert "mobaTelemetryCellWidth" in connected_source
    assert "panel.telemetry_cell_frames.get(cell.key)" in connected_source
    assert "mobaTelemetryKey" in terminal_panel_source
    assert "EXPECTED_MOBA_TELEMETRY_CELL_KEYS" in live_checker_source
    assert "EXPECTED_MOBA_TELEMETRY_CELL_GEOMETRY" in live_checker_source
    assert "expected_moba_telemetry_cells" in live_checker_source
    assert "expected_moba_telemetry_cell_geometry" in live_checker_source
    assert "EXPECTED_MOBA_CONNECTED_SESSION_ROUTE" in live_checker_source
    assert "connected-session-route" in live_checker_source
    assert "expected_moba_connected_session_route" in live_checker_source
    assert "EXPECTED_MOBA_CONNECTED_SESSION_IDENTITY_ROUTE" in live_checker_source
    assert "connected-session-identity-route" in live_checker_source
    assert "expected_moba_connected_session_identity_route" in live_checker_source
    assert "bottom-telemetry-geometry" in live_checker_source
    assert "must not be a text placeholder" in live_checker_source
    assert "window title must be connected target label" in live_checker_source
    assert "MobaXterm-style bottom telemetry geometry" in docs_source
    assert "MobaXterm-style connected-session route" in docs_source
    assert "MobaXterm-style connected-session identity route" in docs_source


def test_mobaxterm_live_connected_session_uses_left_dock_switch() -> None:
    sessions_source = Path("src/remote_ops_workspace/gui_moba_sessions.py").read_text(encoding="utf-8")
    terminal_panel_source = Path("src/remote_ops_workspace/gui_connected_terminal.py").read_text(encoding="utf-8")
    connected_panel_init = terminal_panel_source.split("class MobaConnectedSessionPanel", 1)[1].split(
        "def build_terminal_area", 1
    )[0]

    assert "QSplitter" not in connected_panel_init
    assert "build_sftp" not in connected_panel_init
    assert "moba_left_stack" in sessions_source
    assert "show_moba_connected_dock" in sessions_source
    assert "refresh_moba_left_dock_for_current_tab" in sessions_source
    assert 'set_moba_rail_active("sftp")' in sessions_source


def test_gui_parity_tracks_product_specific_sidebar_identity() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    expected = {
        "securecrt": "securecrt.session-manager-sidebar",
        "termius": "termius.hosts-sidebar",
        "remmina": "remmina.connection-profile-sidebar",
        "mremoteng": "mremoteng.connections-sidebar",
    }
    for preset_id, requirement_id in expected.items():
        requirement_ids = {item["id"] for item in criteria["presets"][preset_id]["requirements"]}
        assert requirement_id in requirement_ids


def test_gui_parity_tracks_product_specific_toolbar_identity() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    expected = {
        "securecrt": "securecrt.session-toolbar",
        "termius": "termius.host-toolbar",
        "remmina": "remmina.viewer-toolbar",
        "mremoteng": "mremoteng.connection-toolbar",
    }
    for preset_id, requirement_id in expected.items():
        requirement_ids = {item["id"] for item in criteria["presets"][preset_id]["requirements"]}
        assert requirement_id in requirement_ids


def test_live_and_static_renderers_share_toolbar_copy() -> None:
    toolbar_source = Path("src/remote_ops_workspace/gui_toolbars.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    assert "GUI_DESIGN_TOOLBAR_COPY" in design_source
    assert "configure_toolbar_copy_for_design" in toolbar_source
    assert "gui_design_toolbar_actions" in renderer_source


def test_gui_parity_tracks_product_specific_status_bars() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    expected = {
        "mobaxterm": "moba.status-segments",
        "securecrt": "securecrt.status-bar",
        "termius": "termius.status-bar",
        "remmina": "remmina.status-bar",
        "mremoteng": "mremoteng.status-bar",
    }
    for preset_id, requirement_id in expected.items():
        requirement_ids = {item["id"] for item in criteria["presets"][preset_id]["requirements"]}
        assert requirement_id in requirement_ids


def test_gui_parity_tracks_product_specific_session_trees() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    expected = {
        "mobaxterm": "moba.session-tree",
        "securecrt": "securecrt.session-tree",
        "termius": "termius.host-tree",
        "remmina": "remmina.protocol-tree",
        "mremoteng": "mremoteng.nested-connection-tree",
    }
    for preset_id, requirement_id in expected.items():
        requirement_ids = {item["id"] for item in criteria["presets"][preset_id]["requirements"]}
        assert requirement_id in requirement_ids
    moba = criteria["presets"]["mobaxterm"]
    assert "moba.session-tree-geometry" in {item["id"] for item in moba["requirements"]}
    assert "moba.session-tree-geometry" in moba["dimension_coverage"]["session_trees"]
    assert "moba.session-tree-geometry" in moba["dimension_coverage"]["sidebars"]
    assert "moba.session-tree-geometry" in moba["dimension_coverage"]["density"]
    assert "moba.session-tree-geometry" in moba["dimension_coverage"]["spacing"]


def test_live_and_static_renderers_share_session_tree_copy() -> None:
    gui_source = Path("src/remote_ops_workspace/gui.py").read_text(encoding="utf-8")
    tree_source = Path("src/remote_ops_workspace/gui_profile_tree.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")
    mobaxterm_design_source = Path("src/remote_ops_workspace/gui_preset_mobaxterm.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    assert "GUI_DESIGN_TREE_ROOT_COPY" in design_source
    assert "GUI_DESIGN_TREE_ROWS" in design_source
    assert "GUI_DESIGN_TREE_ROOT_ICONS" in design_source
    assert "GUI_DESIGN_TREE_ROW_ICONS" in design_source
    assert "GuiMobaSessionTreeChrome" in mobaxterm_design_source
    assert "GUI_DESIGN_MOBA_SESSION_TREE_CHROME" in mobaxterm_design_source
    assert "profile_group_label" in tree_source
    assert "profile_tree_tooltip" in tree_source
    assert "apply_profile_tree_icon" in tree_source
    assert "GENERATED_PROFILE_TREE_ICON_PRESETS" in tree_source
    for preset_id in ("mobaxterm", "securecrt", "termius", "remmina", "mremoteng"):
        assert f'"{preset_id}"' in gui_source
    assert "mobaSessionTreeProfileRowHeight" in tree_source
    assert "TREE_ROW_STATIC_HEIGHT_ROLE" in tree_source
    assert "gui_design_tree_rows" in renderer_source
    assert "gui_design_tree_row_icon_key" in renderer_source
    assert "gui_design_moba_session_tree_chrome" in renderer_source
    assert "chrome.profile_target_x" in renderer_source
    assert "EXPECTED_MOBA_SESSION_TREE_CHROME" in live_checker_source
    assert "moba-session-tree-geometry" in live_checker_source
    assert "expected_moba_session_tree_chrome" in live_checker_source
    assert "MobaXterm-style saved-session tree geometry" in docs_source


def test_static_renderer_tracks_product_specific_sidebar_glyphs() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    tree_source = Path("src/remote_ops_workspace/gui_profile_tree.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")

    expected = {
        "mobaxterm": "moba.session-tree-geometry",
        "securecrt": "securecrt.session-glyphs",
        "termius": "termius.host-glyphs",
        "remmina": "remmina.protocol-glyphs",
        "mremoteng": "mremoteng.connection-glyphs",
    }
    for preset_id, requirement_id in expected.items():
        requirement_ids = {item["id"] for item in criteria["presets"][preset_id]["requirements"]}
        assert requirement_id in requirement_ids
    assert "sidebar_row_icon_key" in renderer_source
    assert "draw_sidebar_row_icon" in renderer_source
    assert "gui_design_tree_row_icon_key" in renderer_source
    assert "ssh2" in renderer_source
    assert "command" in renderer_source
    assert "GENERATED_PROFILE_TREE_ICON_PRESETS" in tree_source
    assert "profile_tree_generated_icon" in tree_source
    assert "EXPECTED_PRODUCT_TREE_ICON_ROWS" in live_checker_source
    assert "check_product_tree_icon_metadata" in live_checker_source
    assert "termius-tree-icons" in live_checker_source
    assert "remmina-tree-icons" in live_checker_source
    assert "mremoteng-tree-icons" in live_checker_source


def test_gui_parity_tracks_product_specific_tab_models() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    expected = {
        "securecrt": "securecrt.tab-model",
        "termius": "termius.tab-model",
        "remmina": "remmina.viewer-tabs",
        "mremoteng": "mremoteng.tab-model",
    }
    for preset_id, requirement_id in expected.items():
        requirement_ids = {item["id"] for item in criteria["presets"][preset_id]["requirements"]}
        assert requirement_id in requirement_ids


def test_live_and_static_renderers_share_tab_copy() -> None:
    home_source = Path("src/remote_ops_workspace/gui_home.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    assert "GUI_DESIGN_TAB_COPY" in design_source
    assert "GUI_DESIGN_HOME_TAB_COPY" in design_source
    assert "gui_design_home_tab_label" in home_source
    assert "gui_design_tab_items" in renderer_source


def test_gui_parity_tracks_product_specific_workspace_surfaces() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    expected = {
        "securecrt": "securecrt.workspace-surface",
        "termius": "termius.workspace-surface",
        "remmina": "remmina.viewer-surface",
        "mremoteng": "mremoteng.workspace-surface",
    }
    for preset_id, requirement_id in expected.items():
        requirement_ids = {item["id"] for item in criteria["presets"][preset_id]["requirements"]}
        assert requirement_id in requirement_ids


def test_live_and_static_renderers_share_workspace_surface_copy() -> None:
    product_workspace_source = Path("src/remote_ops_workspace/gui_product_workspace.py").read_text(encoding="utf-8")
    home_source = Path("src/remote_ops_workspace/gui_home.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    assert "GUI_DESIGN_WORKSPACE_SURFACES" in design_source
    assert "gui_design_workspace_surface" in home_source
    assert "productWorkspaceSurface" in product_workspace_source
    assert "build_product_workspace_surface_evidence" in product_workspace_source
    assert "draw_securecrt_workspace" in renderer_source
    assert "draw_termius_workspace" in renderer_source
    assert "draw_remmina_workspace" in renderer_source
    assert "draw_mremoteng_workspace" in renderer_source


def test_static_renderer_tracks_remmina_and_mremoteng_control_surfaces() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    interaction_source = Path("src/remote_ops_workspace/gui_interaction_states.py").read_text(encoding="utf-8")
    sidebar_source = Path("src/remote_ops_workspace/gui_sidebar.py").read_text(encoding="utf-8")
    product_workspace_source = Path("src/remote_ops_workspace/gui_product_workspace.py").read_text(encoding="utf-8")
    mremoteng_source = Path("src/remote_ops_workspace/gui_mremoteng.py").read_text(encoding="utf-8")
    remmina_source = Path("src/remote_ops_workspace/gui_remmina.py").read_text(encoding="utf-8")
    toolbar_source = Path("src/remote_ops_workspace/gui_toolbars.py").read_text(encoding="utf-8")
    tree_source = Path("src/remote_ops_workspace/gui_profile_tree.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    mremoteng_design_source = Path("src/remote_ops_workspace/gui_preset_mremoteng.py").read_text(encoding="utf-8")
    remmina_design_source = Path("src/remote_ops_workspace/gui_preset_remmina.py").read_text(encoding="utf-8")
    visual_metrics_source = Path("configs/gui_visual_metrics.json").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    remmina_requirements = {item["id"] for item in criteria["presets"]["remmina"]["requirements"]}
    assert "remmina.viewer-controls" in remmina_requirements
    assert "remmina.viewer-control-chrome" in remmina_requirements
    assert "remmina.profile-list-geometry" in remmina_requirements
    assert "remmina.profile-viewer-route" in remmina_requirements
    assert "remmina.profile-filter-route" in remmina_requirements
    assert "remmina.clipboard-route" in remmina_requirements
    assert "remmina.screenshot-route" in remmina_requirements
    assert "remmina.screenshot-live-capture-route" in remmina_requirements
    assert "remmina.sftp-transfer-route" in remmina_requirements
    assert "remmina.sftp-transfer-live-queue-route" in remmina_requirements
    assert "remmina.profile-viewer-route" in criteria["presets"]["remmina"]["dimension_coverage"]["tabs"]
    assert "remmina.profile-viewer-route" in criteria["presets"]["remmina"]["dimension_coverage"]["connected_session_behavior"]
    assert "remmina.profile-viewer-route" in criteria["presets"]["remmina"]["dimension_coverage"]["interaction_states"]
    assert "remmina.profile-filter-route" in criteria["presets"]["remmina"]["dimension_coverage"]["tabs"]
    assert "remmina.profile-filter-route" in criteria["presets"]["remmina"]["dimension_coverage"]["session_trees"]
    assert (
        "remmina.profile-filter-route"
        in criteria["presets"]["remmina"]["dimension_coverage"]["connected_session_behavior"]
    )
    assert "remmina.profile-filter-route" in criteria["presets"]["remmina"]["dimension_coverage"]["interaction_states"]
    assert "remmina.clipboard-route" in criteria["presets"]["remmina"]["dimension_coverage"]["tabs"]
    assert "remmina.clipboard-route" in criteria["presets"]["remmina"]["dimension_coverage"]["toolbars"]
    assert "remmina.clipboard-route" in criteria["presets"]["remmina"]["dimension_coverage"]["connected_session_behavior"]
    assert "remmina.clipboard-route" in criteria["presets"]["remmina"]["dimension_coverage"]["file_monitoring_panels"]
    assert "remmina.clipboard-route" in criteria["presets"]["remmina"]["dimension_coverage"]["status_bars"]
    assert "remmina.clipboard-route" in criteria["presets"]["remmina"]["dimension_coverage"]["interaction_states"]
    assert "remmina.screenshot-route" in criteria["presets"]["remmina"]["dimension_coverage"]["tabs"]
    assert "remmina.screenshot-route" in criteria["presets"]["remmina"]["dimension_coverage"]["toolbars"]
    assert "remmina.screenshot-route" in criteria["presets"]["remmina"]["dimension_coverage"]["connected_session_behavior"]
    assert "remmina.screenshot-route" in criteria["presets"]["remmina"]["dimension_coverage"]["file_monitoring_panels"]
    assert "remmina.screenshot-route" in criteria["presets"]["remmina"]["dimension_coverage"]["status_bars"]
    assert "remmina.screenshot-route" in criteria["presets"]["remmina"]["dimension_coverage"]["interaction_states"]
    assert "remmina.screenshot-live-capture-route" in criteria["presets"]["remmina"]["dimension_coverage"]["navigation"]
    assert "remmina.screenshot-live-capture-route" in criteria["presets"]["remmina"]["dimension_coverage"]["panes"]
    assert "remmina.screenshot-live-capture-route" in criteria["presets"]["remmina"]["dimension_coverage"]["tabs"]
    assert "remmina.screenshot-live-capture-route" in criteria["presets"]["remmina"]["dimension_coverage"]["toolbars"]
    assert (
        "remmina.screenshot-live-capture-route"
        in criteria["presets"]["remmina"]["dimension_coverage"]["connected_session_behavior"]
    )
    assert (
        "remmina.screenshot-live-capture-route"
        in criteria["presets"]["remmina"]["dimension_coverage"]["file_monitoring_panels"]
    )
    assert "remmina.screenshot-live-capture-route" in criteria["presets"]["remmina"]["dimension_coverage"]["status_bars"]
    assert (
        "remmina.screenshot-live-capture-route"
        in criteria["presets"]["remmina"]["dimension_coverage"]["interaction_states"]
    )
    for dimension_key in [
        "layout",
        "navigation",
        "panes",
        "tabs",
        "toolbars",
        "connected_session_behavior",
        "file_monitoring_panels",
        "status_bars",
        "interaction_states",
    ]:
        assert (
            "remmina.sftp-transfer-live-queue-route"
            in criteria["presets"]["remmina"]["dimension_coverage"][dimension_key]
        )
    for dimension_key in [
        "layout",
        "navigation",
        "panes",
        "tabs",
        "sidebars",
        "toolbars",
        "session_trees",
        "connected_session_behavior",
        "file_monitoring_panels",
        "status_bars",
        "density",
        "spacing",
        "interaction_states",
    ]:
        assert "remmina.sftp-transfer-route" in criteria["presets"]["remmina"]["dimension_coverage"][dimension_key]
    mremoteng_requirements = {item["id"] for item in criteria["presets"]["mremoteng"]["requirements"]}
    assert "mremoteng.top-chrome" in mremoteng_requirements
    assert "mremoteng.document-controls" in mremoteng_requirements
    assert "mremoteng.document-control-chrome" in mremoteng_requirements
    assert "mremoteng.property-grid-chrome" in mremoteng_requirements
    assert "mremoteng.connection-document-route" in mremoteng_requirements
    assert "mremoteng.connection-reconnect-live-route" in mremoteng_requirements
    assert "mremoteng.document-filter-route" in mremoteng_requirements
    assert "mremoteng.inheritance-route" in mremoteng_requirements
    assert "mremoteng.top-chrome" in criteria["presets"]["mremoteng"]["dimension_coverage"]["toolbars"]
    assert "mremoteng.connection-document-route" in criteria["presets"]["mremoteng"]["dimension_coverage"]["tabs"]
    assert "mremoteng.connection-document-route" in criteria["presets"]["mremoteng"]["dimension_coverage"]["session_trees"]
    assert "mremoteng.connection-document-route" in criteria["presets"]["mremoteng"]["dimension_coverage"]["connected_session_behavior"]
    assert "mremoteng.connection-document-route" in criteria["presets"]["mremoteng"]["dimension_coverage"]["interaction_states"]
    for dimension_key in [
        "layout",
        "navigation",
        "panes",
        "tabs",
        "sidebars",
        "toolbars",
        "session_trees",
        "connected_session_behavior",
        "status_bars",
        "density",
        "spacing",
        "interaction_states",
    ]:
        assert (
            "mremoteng.connection-reconnect-live-route"
            in criteria["presets"]["mremoteng"]["dimension_coverage"][dimension_key]
        )
    assert "mremoteng.document-filter-route" in criteria["presets"]["mremoteng"]["dimension_coverage"]["tabs"]
    assert "mremoteng.document-filter-route" in criteria["presets"]["mremoteng"]["dimension_coverage"]["session_trees"]
    assert (
        "mremoteng.document-filter-route"
        in criteria["presets"]["mremoteng"]["dimension_coverage"]["connected_session_behavior"]
    )
    assert "mremoteng.document-filter-route" in criteria["presets"]["mremoteng"]["dimension_coverage"]["interaction_states"]
    assert "mremoteng.inheritance-route" in criteria["presets"]["mremoteng"]["dimension_coverage"]["layout"]
    assert "mremoteng.inheritance-route" in criteria["presets"]["mremoteng"]["dimension_coverage"]["tabs"]
    assert "mremoteng.inheritance-route" in criteria["presets"]["mremoteng"]["dimension_coverage"]["session_trees"]
    assert (
        "mremoteng.inheritance-route"
        in criteria["presets"]["mremoteng"]["dimension_coverage"]["connected_session_behavior"]
    )
    assert "mremoteng.inheritance-route" in criteria["presets"]["mremoteng"]["dimension_coverage"]["interaction_states"]
    assert "GuiMRemoteNgTopChrome" in mremoteng_design_source
    assert "gui_design_mremoteng_top_chrome" in mremoteng_design_source
    assert "GuiMRemoteNgDocumentControl" in mremoteng_design_source
    assert "gui_design_mremoteng_document_controls" in mremoteng_design_source
    assert "GuiMRemoteNgPropertyGridChrome" in mremoteng_design_source
    assert "gui_design_mremoteng_property_grid_chrome" in mremoteng_design_source
    assert "GuiMRemoteNgConnectionDocumentRoute" in mremoteng_design_source
    assert "GuiMRemoteNgDocumentFilterRoute" in mremoteng_design_source
    assert "GUI_DESIGN_MREMOTENG_DOCUMENT_FILTER_ROUTE" in mremoteng_design_source
    assert "GuiMRemoteNgInheritanceRoute" in mremoteng_design_source
    assert "GUI_DESIGN_MREMOTENG_INHERITANCE_ROUTE" in mremoteng_design_source
    assert "gui_design_mremoteng_connection_document_route" in mremoteng_design_source
    assert "gui_design_mremoteng_document_filter_route" in mremoteng_design_source
    assert "gui_design_mremoteng_inheritance_route" in mremoteng_design_source
    assert "mRemoteNgTopToolbarIconKey" in toolbar_source
    assert "build_mremoteng_document_controls_evidence" in product_workspace_source
    assert "mRemoteNgDocumentControlKey" in mremoteng_source
    assert "mRemoteNgDocumentRenderSource" in mremoteng_source
    assert "mRemoteNgConnectionRouteKey" in mremoteng_source
    assert "mRemoteNgConnectionRouteActive" in mremoteng_source
    assert "apply_mremoteng_reconnect_route_properties" in mremoteng_source
    assert "handle_mremoteng_document_reconnect" in mremoteng_source
    assert "route.live_triggered_property" in mremoteng_source
    assert "mRemoteNgDocumentFilterRouteKey" in mremoteng_source
    assert "mRemoteNgInheritanceRouteKey" in product_workspace_source
    assert "mRemoteNgInheritanceRouteInheritedValue" in product_workspace_source
    assert "MREMOTENG_FILTER_ROUTE_KEY_ROLE" in tree_source
    assert "mremoteng_document_control_icon" in mremoteng_source
    assert "self.build_mremoteng_config_dock()" in sidebar_source
    assert "mRemoteNgPropertyRowKey" in mremoteng_source
    assert "GuiRemminaViewerControl" in remmina_design_source
    assert "GuiRemminaProfileListChrome" in remmina_design_source
    assert "GuiRemminaProfileViewerRoute" in remmina_design_source
    assert "GuiRemminaProfileFilterRoute" in remmina_design_source
    assert "GUI_DESIGN_REMMINA_PROFILE_FILTER_ROUTE" in remmina_design_source
    assert "GuiRemminaClipboardRoute" in remmina_design_source
    assert "GUI_DESIGN_REMMINA_CLIPBOARD_ROUTE" in remmina_design_source
    assert "GuiRemminaScreenshotRoute" in remmina_design_source
    assert "GUI_DESIGN_REMMINA_SCREENSHOT_ROUTE" in remmina_design_source
    assert "GuiRemminaSftpTransferRoute" in remmina_design_source
    assert "GUI_DESIGN_REMMINA_SFTP_TRANSFER_ROUTE" in remmina_design_source
    assert "handler=\"handle_remmina_sftp_transfer_action\"" in remmina_design_source
    assert "live_triggered_property=\"remminaSftpTransferRouteLiveTriggered\"" in remmina_design_source
    assert "gui_design_remmina_profile_filter_route" in remmina_design_source
    assert "gui_design_remmina_clipboard_route" in remmina_design_source
    assert "gui_design_remmina_screenshot_route" in remmina_design_source
    assert "gui_design_remmina_sftp_transfer_route" in remmina_design_source
    assert "gui_design_remmina_profile_viewer_route" in remmina_design_source
    assert "static_width" in remmina_design_source
    assert "live_button_height" in remmina_design_source
    assert "static_row_start_y" in remmina_design_source
    assert "gui_design_remmina_viewer_controls" in remmina_design_source
    assert "build_remmina_viewer_controls_evidence" in product_workspace_source
    assert "remmina_profile_filter" in remmina_source
    assert "remminaViewerControlKey" in remmina_source
    assert "remminaViewerControlStaticWidth" in remmina_source
    assert "remminaViewerControlRenderSource" in remmina_source
    assert "remminaProfileViewerRouteKey" in remmina_source
    assert "remminaProfileViewerRouteActive" in remmina_source
    assert "remminaProfileFilterRouteKey" in remmina_source
    assert "filter_remmina_profile_rows" in remmina_source
    assert "filter_input.textChanged.connect" in remmina_source
    assert "remminaClipboardRouteKey" in remmina_source
    assert "remminaClipboardRouteActive" in remmina_source
    assert "remminaClipboardRouteState" in remmina_source
    assert "remminaScreenshotRouteKey" in remmina_source
    assert "remminaScreenshotRouteActive" in remmina_source
    assert "remminaScreenshotRouteArtifact" in remmina_source
    assert "apply_remmina_screenshot_capture_route_properties" in remmina_source
    assert "handle_remmina_screenshot_capture" in remmina_source
    assert "route.live_triggered_property" in remmina_source
    assert "remminaSftpTransferRouteKey" in remmina_source
    assert "remminaSftpTransferRoutePath" in remmina_source
    assert "remminaSftpTransferRouteQueueState" in remmina_source
    assert "apply_remmina_sftp_transfer_action_route_properties" in remmina_source
    assert "handle_remmina_sftp_transfer_action" in remmina_source
    assert "route.live_triggered_property" in remmina_source
    assert "remminaProfileStaticRowStartY" in remmina_source
    assert "remminaProfileLiveRowMinHeight" in remmina_source
    assert "remminaProfileFilter" in live_checker_source
    assert "draw_remmina_viewer_control_icon" in renderer_source
    assert "gui_design_remmina_viewer_controls" in renderer_source
    assert "route.viewer_control_key" in renderer_source
    assert "route.active_tab_label" in renderer_source
    assert "gui_design_remmina_profile_filter_route" in renderer_source
    assert "remmina_profile_filter_route.expected_query" in renderer_source
    assert "gui_design_remmina_clipboard_route" in renderer_source
    assert "clipboard_route.viewer_control_key" in renderer_source
    assert "clipboard_route.status_segment" in renderer_source
    assert "gui_design_remmina_screenshot_route" in renderer_source
    assert "screenshot_route.viewer_control_key" in renderer_source
    assert "screenshot_route.capture_artifact" in renderer_source
    assert "screenshot_route.handler" in renderer_source
    assert "screenshot_route.live_triggered_property" in renderer_source
    assert "gui_design_remmina_sftp_transfer_route" in renderer_source
    assert "draw_remmina_sftp_transfer_panel" in renderer_source
    assert "sftp_transfer_route.active_row_name" in renderer_source
    assert "route.action_key" in renderer_source
    assert "handle_remmina_sftp_transfer_action" in renderer_source
    assert "route.live_triggered_property" in renderer_source
    assert "control.static_width" in renderer_source
    assert "control.static_icon_size" in renderer_source
    assert "chrome.static_row_step" in renderer_source
    assert "profile-filter-focus" in visual_metrics_source
    assert "active-viewer-tab" in visual_metrics_source
    assert "transfer-toolbar-checked" in visual_metrics_source
    assert "viewer-control-glyph-cluster" in visual_metrics_source
    assert "check_live_remmina_viewer_controls" in live_checker_source
    assert "remmina-viewer-control-geometry" in live_checker_source
    assert "remmina-profile-list-geometry" in live_checker_source
    assert "EXPECTED_REMMINA_PROFILE_VIEWER_ROUTE" in live_checker_source
    assert "remmina-profile-viewer-route" in live_checker_source
    assert "expected_remmina_profile_viewer_route" in live_checker_source
    assert "EXPECTED_REMMINA_PROFILE_FILTER_ROUTE" in live_checker_source
    assert "check_live_remmina_profile_filter_route" in live_checker_source
    assert "remmina-profile-filter-route" in live_checker_source
    assert "expected_remmina_profile_filter_route" in live_checker_source
    assert "EXPECTED_REMMINA_CLIPBOARD_ROUTE" in live_checker_source
    assert "check_live_remmina_clipboard_route" in live_checker_source
    assert "remmina-clipboard-route" in live_checker_source
    assert "expected_remmina_clipboard_route" in live_checker_source
    assert "EXPECTED_REMMINA_SCREENSHOT_ROUTE" in live_checker_source
    assert "check_live_remmina_screenshot_route" in live_checker_source
    assert "check_remmina_screenshot_live_capture" in live_checker_source
    assert "remmina-screenshot-route" in live_checker_source
    assert "remmina-screenshot-live-capture-route" in live_checker_source
    assert "expected_remmina_screenshot_route" in live_checker_source
    assert "route.live_triggered_property" in live_checker_source
    assert "EXPECTED_REMMINA_SFTP_TRANSFER_ROUTE" in live_checker_source
    assert "check_live_remmina_sftp_transfer_route" in live_checker_source
    assert "check_remmina_sftp_transfer_live_action" in live_checker_source
    assert "remmina-sftp-transfer-route" in live_checker_source
    assert "remmina-sftp-transfer-live-queue-route" in live_checker_source
    assert "expected_remmina_sftp_transfer_route" in live_checker_source
    assert "Remmina-style profile-viewer route" in docs_source
    assert "Remmina-style profile filter route" in docs_source
    assert "Remmina-style clipboard route" in docs_source
    assert "Remmina-style screenshot route" in docs_source
    assert "Remmina-style screenshot live capture route" in docs_source
    assert "Remmina-style SFTP transfer route" in docs_source
    assert "Remmina-style SFTP transfer live queue route" in docs_source
    assert "remminaProfileLiveRowMinHeight" in live_checker_source
    assert "draw_mremoteng_title_bar" in renderer_source
    assert "draw_mremoteng_toolbar" in renderer_source
    assert "gui_design_mremoteng_top_chrome" in renderer_source
    assert "draw_mremoteng_document_toolbar" in renderer_source
    assert "gui_design_mremoteng_document_controls" in renderer_source
    assert "draw_mremoteng_document_control_icon" in renderer_source
    assert "draw_mremoteng_property_grid" in renderer_source
    assert "gui_design_mremoteng_property_grid_chrome" in renderer_source
    assert "route.document_control_key" in renderer_source
    assert "route.active_tab_label" in renderer_source
    assert "route.handler" in renderer_source
    assert "route.reconnect_state" in renderer_source
    assert "gui_design_mremoteng_document_filter_route" in renderer_source
    assert "mremoteng_document_filter_route.expected_query" in renderer_source
    assert "gui_design_mremoteng_inheritance_route" in renderer_source
    assert "inheritance_route.property_row_key" in renderer_source
    assert "inheritance_route.inherited_value" in renderer_source
    assert "check_live_mremoteng_top_chrome" in live_checker_source
    assert "mremoteng-top-chrome" in live_checker_source
    assert "check_live_mremoteng_document_controls" in live_checker_source
    assert "mremoteng-document-control-geometry" in live_checker_source
    assert "mRemoteNgDocumentRenderSource" in live_checker_source
    assert "check_live_mremoteng_property_grid" in live_checker_source
    assert "EXPECTED_MREMOTENG_CONNECTION_DOCUMENT_ROUTE" in live_checker_source
    assert "mremoteng-connection-document-route" in live_checker_source
    assert "check_mremoteng_reconnect_live_route" in live_checker_source
    assert "mremoteng-connection-reconnect-live-route" in live_checker_source
    assert "route.live_triggered_property" in live_checker_source
    assert "expected_mremoteng_connection_document_route" in live_checker_source
    assert "EXPECTED_MREMOTENG_DOCUMENT_FILTER_ROUTE" in live_checker_source
    assert "check_live_mremoteng_document_filter_route" in live_checker_source
    assert "mremoteng-document-filter-route" in live_checker_source
    assert "expected_mremoteng_document_filter_route" in live_checker_source
    assert "EXPECTED_MREMOTENG_INHERITANCE_ROUTE" in live_checker_source
    assert "check_live_mremoteng_inheritance_route" in live_checker_source
    assert "mremoteng-inheritance-route" in live_checker_source
    assert "expected_mremoteng_inheritance_route" in live_checker_source
    assert "mRemoteNG-style connection-document route" in docs_source
    assert "mRemoteNG-style reconnect live route" in docs_source
    assert "mRemoteNG-style document filter route" in docs_source
    assert "mRemoteNG-style inheritance route" in docs_source
    assert "draw_mremoteng_config_grid" in renderer_source
    assert "mRemoteNgDocumentFilter" in interaction_source
    assert "mRemoteNgDocumentFilter" in live_checker_source
    assert "document-filter-focus" in visual_metrics_source
    assert "document-external-tool-checked" in visual_metrics_source
    assert "rdp-control-glyph-cluster" in visual_metrics_source
    assert "property-grid-inherited-rows" in visual_metrics_source


def test_static_renderer_tracks_securecrt_and_termius_workflow_surfaces() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    interaction_source = Path("src/remote_ops_workspace/gui_interaction_states.py").read_text(encoding="utf-8")
    sidebar_source = Path("src/remote_ops_workspace/gui_sidebar.py").read_text(encoding="utf-8")
    product_workspace_source = Path("src/remote_ops_workspace/gui_product_workspace.py").read_text(encoding="utf-8")
    securecrt_source = Path("src/remote_ops_workspace/gui_securecrt.py").read_text(encoding="utf-8")
    termius_source = Path("src/remote_ops_workspace/gui_termius.py").read_text(encoding="utf-8")
    toolbar_source = Path("src/remote_ops_workspace/gui_toolbars.py").read_text(encoding="utf-8")
    tree_source = Path("src/remote_ops_workspace/gui_profile_tree.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")
    securecrt_design_source = Path("src/remote_ops_workspace/gui_preset_securecrt.py").read_text(encoding="utf-8")
    termius_design_source = Path("src/remote_ops_workspace/gui_preset_termius.py").read_text(encoding="utf-8")
    visual_metrics_source = Path("configs/gui_visual_metrics.json").read_text(encoding="utf-8")
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")

    securecrt_requirements = {item["id"] for item in criteria["presets"]["securecrt"]["requirements"]}
    assert "securecrt.command-window" in securecrt_requirements
    assert "securecrt.command-window-chrome" in securecrt_requirements
    assert "securecrt.command-window-send-route" in securecrt_requirements
    assert "securecrt.command-window-live-send-route" in securecrt_requirements
    assert "securecrt.session-manager-chrome" in securecrt_requirements
    assert "securecrt.session-manager-route" in securecrt_requirements
    assert "securecrt.session-manager-filter-route" in securecrt_requirements
    assert "securecrt.sftp-tab-route" in securecrt_requirements
    assert "securecrt.sftp-browser-route" in securecrt_requirements
    assert "securecrt.sftp-browser-live-action-route" in securecrt_requirements
    assert "securecrt.top-chrome" in securecrt_requirements
    assert "securecrt.session-status-geometry" in securecrt_requirements
    assert "securecrt.command-window-geometry" in securecrt_requirements
    assert "securecrt.command-window-send-route" in criteria["presets"]["securecrt"]["dimension_coverage"]["layout"]
    assert "securecrt.command-window-send-route" in criteria["presets"]["securecrt"]["dimension_coverage"]["connected_session_behavior"]
    assert "securecrt.command-window-send-route" in criteria["presets"]["securecrt"]["dimension_coverage"]["interaction_states"]
    assert "securecrt.command-window-live-send-route" in criteria["presets"]["securecrt"]["dimension_coverage"]["layout"]
    assert "securecrt.command-window-live-send-route" in criteria["presets"]["securecrt"]["dimension_coverage"][
        "connected_session_behavior"
    ]
    assert "securecrt.command-window-live-send-route" in criteria["presets"]["securecrt"]["dimension_coverage"][
        "status_bars"
    ]
    assert "securecrt.command-window-live-send-route" in criteria["presets"]["securecrt"]["dimension_coverage"][
        "interaction_states"
    ]
    assert "securecrt.session-manager-geometry" in securecrt_requirements
    assert "securecrt.session-manager-route" in criteria["presets"]["securecrt"]["dimension_coverage"]["tabs"]
    assert "securecrt.session-manager-route" in criteria["presets"]["securecrt"]["dimension_coverage"]["session_trees"]
    assert "securecrt.session-manager-route" in criteria["presets"]["securecrt"]["dimension_coverage"]["connected_session_behavior"]
    assert "securecrt.session-manager-route" in criteria["presets"]["securecrt"]["dimension_coverage"]["interaction_states"]
    assert "securecrt.session-manager-filter-route" in criteria["presets"]["securecrt"]["dimension_coverage"]["navigation"]
    assert "securecrt.session-manager-filter-route" in criteria["presets"]["securecrt"]["dimension_coverage"]["session_trees"]
    assert "securecrt.session-manager-filter-route" in criteria["presets"]["securecrt"]["dimension_coverage"]["interaction_states"]
    for dimension_key in [
        "layout",
        "navigation",
        "panes",
        "tabs",
        "sidebars",
        "toolbars",
        "session_trees",
        "connected_session_behavior",
        "file_monitoring_panels",
        "status_bars",
        "density",
        "spacing",
        "interaction_states",
    ]:
        assert "securecrt.sftp-tab-route" in criteria["presets"]["securecrt"]["dimension_coverage"][
            dimension_key
        ]
        assert "securecrt.sftp-browser-route" in criteria["presets"]["securecrt"]["dimension_coverage"][
            dimension_key
        ]
    for dimension_key in [
        "layout",
        "navigation",
        "panes",
        "tabs",
        "toolbars",
        "connected_session_behavior",
        "file_monitoring_panels",
        "status_bars",
        "interaction_states",
    ]:
        assert "securecrt.sftp-browser-live-action-route" in criteria["presets"]["securecrt"]["dimension_coverage"][
            dimension_key
        ]
    assert "securecrt.top-chrome" in criteria["presets"]["securecrt"]["dimension_coverage"]["toolbars"]
    termius_requirements = {item["id"] for item in criteria["presets"]["termius"]["requirements"]}
    assert "termius.workflow-cards" in termius_requirements
    assert "termius.hosts-sidebar-chrome" in termius_requirements
    assert "termius.header-chip-chrome" in termius_requirements
    assert "termius.host-identity-geometry" in termius_requirements
    assert "termius.sync-route" in termius_requirements
    assert "termius.host-selection-route" in termius_requirements
    assert "termius.port-forward-route" in termius_requirements
    assert "termius.snippet-route" in termius_requirements
    assert "termius.snippet-live-run-route" in termius_requirements
    assert "termius.files-browser-route" in termius_requirements
    assert "termius.files-browser-live-sync-route" in termius_requirements
    assert "termius.host-selection-route" in criteria["presets"]["termius"]["dimension_coverage"]["tabs"]
    assert "termius.host-selection-route" in criteria["presets"]["termius"]["dimension_coverage"]["session_trees"]
    assert "termius.host-selection-route" in criteria["presets"]["termius"]["dimension_coverage"]["connected_session_behavior"]
    assert "termius.sync-route" in criteria["presets"]["termius"]["dimension_coverage"]["connected_session_behavior"]
    assert "termius.sync-route" in criteria["presets"]["termius"]["dimension_coverage"]["interaction_states"]
    assert "termius.port-forward-route" in criteria["presets"]["termius"]["dimension_coverage"]["tabs"]
    assert "termius.port-forward-route" in criteria["presets"]["termius"]["dimension_coverage"]["toolbars"]
    assert "termius.port-forward-route" in criteria["presets"]["termius"]["dimension_coverage"]["status_bars"]
    assert "termius.port-forward-route" in criteria["presets"]["termius"]["dimension_coverage"]["connected_session_behavior"]
    assert "termius.snippet-route" in criteria["presets"]["termius"]["dimension_coverage"]["tabs"]
    assert "termius.snippet-route" in criteria["presets"]["termius"]["dimension_coverage"]["panes"]
    assert "termius.snippet-route" in criteria["presets"]["termius"]["dimension_coverage"]["connected_session_behavior"]
    assert "termius.snippet-live-run-route" in criteria["presets"]["termius"]["dimension_coverage"]["layout"]
    assert "termius.snippet-live-run-route" in criteria["presets"]["termius"]["dimension_coverage"]["navigation"]
    assert "termius.snippet-live-run-route" in criteria["presets"]["termius"]["dimension_coverage"]["panes"]
    assert "termius.snippet-live-run-route" in criteria["presets"]["termius"]["dimension_coverage"]["tabs"]
    assert "termius.snippet-live-run-route" in criteria["presets"]["termius"]["dimension_coverage"]["toolbars"]
    assert (
        "termius.snippet-live-run-route"
        in criteria["presets"]["termius"]["dimension_coverage"]["connected_session_behavior"]
    )
    assert "termius.snippet-live-run-route" in criteria["presets"]["termius"]["dimension_coverage"]["status_bars"]
    assert "termius.snippet-live-run-route" in criteria["presets"]["termius"]["dimension_coverage"]["density"]
    assert "termius.snippet-live-run-route" in criteria["presets"]["termius"]["dimension_coverage"]["spacing"]
    assert (
        "termius.snippet-live-run-route"
        in criteria["presets"]["termius"]["dimension_coverage"]["interaction_states"]
    )
    for dimension_key in [
        "layout",
        "navigation",
        "panes",
        "tabs",
        "sidebars",
        "toolbars",
        "session_trees",
        "connected_session_behavior",
        "file_monitoring_panels",
        "status_bars",
        "density",
        "spacing",
        "interaction_states",
    ]:
        assert "termius.files-browser-route" in criteria["presets"]["termius"]["dimension_coverage"][
            dimension_key
        ]
    for dimension_key in [
        "layout",
        "navigation",
        "panes",
        "tabs",
        "toolbars",
        "connected_session_behavior",
        "file_monitoring_panels",
        "status_bars",
        "interaction_states",
    ]:
        assert "termius.files-browser-live-sync-route" in criteria["presets"]["termius"]["dimension_coverage"][
            dimension_key
        ]
    assert "GuiSecureCrtCommandWindowChrome" in securecrt_design_source
    assert "GuiSecureCrtCommandWindowSendRoute" in securecrt_design_source
    assert "GUI_DESIGN_SECURECRT_COMMAND_WINDOW_SEND_ROUTE" in securecrt_design_source
    assert "static_control_y" in securecrt_design_source
    assert "gui_design_securecrt_command_window_chrome" in securecrt_design_source
    assert "gui_design_securecrt_command_window_send_route" in securecrt_design_source
    assert "GuiSecureCrtSessionManagerChrome" in securecrt_design_source
    assert "GuiSecureCrtSessionManagerRoute" in securecrt_design_source
    assert "GuiSecureCrtSessionManagerFilterRoute" in securecrt_design_source
    assert "GuiSecureCrtSftpTabRoute" in securecrt_design_source
    assert "GuiSecureCrtSftpBrowserRoute" in securecrt_design_source
    assert "GUI_DESIGN_SECURECRT_SESSION_MANAGER_ROUTE" in securecrt_design_source
    assert "GUI_DESIGN_SECURECRT_SESSION_MANAGER_FILTER_ROUTE" in securecrt_design_source
    assert "GUI_DESIGN_SECURECRT_SFTP_TAB_ROUTE" in securecrt_design_source
    assert "GUI_DESIGN_SECURECRT_SFTP_BROWSER_ROUTE" in securecrt_design_source
    assert "static_button_size" in securecrt_design_source
    assert "live_button_size" in securecrt_design_source
    assert "render_source" in securecrt_design_source
    assert "GuiSecureCrtSessionStatusStrip" in securecrt_design_source
    assert "static_cell_start_x" in securecrt_design_source
    assert "gui_design_securecrt_session_manager_chrome" in securecrt_design_source
    assert "gui_design_securecrt_session_manager_route" in securecrt_design_source
    assert "gui_design_securecrt_session_manager_filter_route" in securecrt_design_source
    assert "gui_design_securecrt_sftp_tab_route" in securecrt_design_source
    assert "gui_design_securecrt_sftp_browser_route" in securecrt_design_source
    assert "GuiSecureCrtTopChrome" in securecrt_design_source
    assert "gui_design_securecrt_top_chrome" in securecrt_design_source
    assert "GuiTermiusHeaderChip" in termius_design_source
    assert "GuiTermiusHostsChrome" in termius_design_source
    assert "GuiTermiusHostIdentityStrip" in termius_design_source
    assert "GuiTermiusSyncRoute" in termius_design_source
    assert "GUI_DESIGN_TERMIUS_SYNC_ROUTE" in termius_design_source
    assert "GuiTermiusHostSelectionRoute" in termius_design_source
    assert "GUI_DESIGN_TERMIUS_HOST_SELECTION_ROUTE" in termius_design_source
    assert "GuiTermiusPortForwardRoute" in termius_design_source
    assert "GUI_DESIGN_TERMIUS_PORT_FORWARD_ROUTE" in termius_design_source
    assert "GuiTermiusSnippetRoute" in termius_design_source
    assert "GUI_DESIGN_TERMIUS_SNIPPET_ROUTE" in termius_design_source
    assert "termiusSnippetRunAction" in termius_design_source
    assert "termiusSnippetRunShortcut" in termius_design_source
    assert "GuiTermiusFilesBrowserRoute" in termius_design_source
    assert "GUI_DESIGN_TERMIUS_FILES_BROWSER_ROUTE" in termius_design_source
    assert "handler=\"handle_termius_files_sync\"" in termius_design_source
    assert "action_key=\"sync\"" in termius_design_source
    assert "live_triggered_property=\"termiusFilesRouteLiveTriggered\"" in termius_design_source
    assert "static_cell_start_x" in securecrt_design_source
    assert "gui_design_termius_hosts_chrome" in design_source
    assert "gui_design_termius_header_chips" in termius_design_source
    assert "gui_design_termius_sync_route" in termius_design_source
    assert "gui_design_termius_host_selection_route" in termius_design_source
    assert "gui_design_termius_port_forward_route" in termius_design_source
    assert "gui_design_termius_snippet_route" in termius_design_source
    assert "gui_design_termius_files_browser_route" in termius_design_source
    assert "build_securecrt_command_window_evidence" in product_workspace_source
    assert "secureCrtCommandStaticControlY" in securecrt_source
    assert "secureCrtCommandLiveSendMinWidth" in securecrt_source
    assert "secureCrtCommandRouteKey" in securecrt_source
    assert "secureCrtCommandRouteCommand" in securecrt_source
    assert "secureCrtCommandRouteSendLabel" in securecrt_source
    assert "self.build_securecrt_session_manager_chrome()" in sidebar_source
    assert "secureCrtSessionManagerLiveButtonSize" in securecrt_source
    assert "secureCrtSessionManagerRenderSource" in securecrt_source
    assert "secureCrtSessionRouteKey" in securecrt_source
    assert "secureCrtSessionRouteActive" in securecrt_source
    assert "secureCrtSessionRouteActiveTab" in securecrt_source
    assert "secureCrtSessionFilterRouteKey" in securecrt_source
    assert "SECURECRT_FILTER_ROUTE_MATCHED_ROLE" in tree_source
    assert "secureCrtSftpTabRouteKey" in product_workspace_source
    assert "SECURECRT_SFTP_ROUTE_TAB_ROLE" in tree_source
    assert "secureCrtSftpTabRouteTransferState" in product_workspace_source
    assert "secureCrtSftpBrowserRouteKey" in securecrt_source
    assert "secureCrtSftpBrowserPath" in securecrt_source
    assert "secureCrtSftpBrowserQueueState" in securecrt_source
    assert "apply_securecrt_sftp_browser_action_route_properties" in securecrt_source
    assert "handle_securecrt_sftp_browser_action" in securecrt_source
    assert "route.live_triggered_property" in securecrt_source
    assert "securecrt_session_manager_action_icon" in securecrt_source
    assert "secureCrtSessionStatusStaticCellStartX" in securecrt_source
    assert "secureCrtSessionStatusLiveCellHeight" in securecrt_source
    menu_source = Path("src/remote_ops_workspace/gui_menus.py").read_text(encoding="utf-8")
    assert "def configure_menu_bar_for_design" in menu_source
    activation_source = Path("src/remote_ops_workspace/gui_design_activation.py").read_text(encoding="utf-8")
    assert "self.configure_menu_bar_for_design(preset)" in activation_source
    assert "secureCrtTopToolbarIconKey" in toolbar_source
    assert "self.build_termius_hosts_chrome()" in sidebar_source
    assert "termiusHostSearch" in interaction_source
    assert "build_termius_header_chips_evidence" in product_workspace_source
    assert "termiusHeaderChipKey" in termius_source
    assert "termiusHostIdentityStaticCellStartX" in termius_source
    assert "termiusHostIdentityLiveCellHeight" in termius_source
    assert "termiusSyncRouteKey" in termius_source
    assert "termiusSyncRouteState" in termius_source
    assert "termiusSyncRouteHeaderChipKey" in termius_source
    assert "termiusHostRouteKey" in termius_source
    assert "termiusHostRouteActiveTab" in termius_source
    assert "termiusPortForwardRouteKey" in termius_source
    assert "termiusPortForwardRouteIdentityValue" in termius_source
    assert "termiusPortForwardRouteState" in termius_source
    assert "termiusSnippetRouteKey" in product_workspace_source
    assert "termiusSnippetRouteCommand" in product_workspace_source
    assert "termiusSnippetRouteIdentityValue" in termius_source
    assert "handle_termius_snippet_run" in product_workspace_source
    assert "route.live_triggered_property" in termius_source
    assert "route.action_object" in product_workspace_source
    assert "termiusFilesRouteKey" in termius_source
    assert "termiusFilesRoutePath" in termius_source
    assert "termiusFilesRouteQueueState" in termius_source
    assert "apply_termius_files_sync_route_properties" in termius_source
    assert "handle_termius_files_sync" in termius_source
    assert "route.live_triggered_property" in termius_source
    assert "TERMIUS_HOST_ROUTE_SELECTED_ROLE" in tree_source
    assert "secureCrtCommandWindowKey" in securecrt_source
    assert "secureCrtSessionManagerActionKey" in securecrt_source
    assert "draw_securecrt_command_window" in renderer_source
    assert "chrome.static_send_width" in renderer_source
    assert "draw_securecrt_session_manager_chrome" in renderer_source
    assert "draw_securecrt_session_manager_action_icon" in renderer_source
    assert "action.static_button_size" in renderer_source
    assert "draw_securecrt_session_tree" in renderer_source
    assert "draw_securecrt_session_status_strip" in renderer_source
    assert "chrome.static_cell_gap" in renderer_source
    assert "gui_design_tree_root_copy" in renderer_source
    assert "gui_design_securecrt_command_window_chrome" in renderer_source
    assert "gui_design_securecrt_command_window_send_route" in renderer_source
    assert "send_route.command_input_object" in renderer_source
    assert "send_route.send_control_object" in renderer_source
    assert "gui_design_securecrt_session_manager_chrome" in renderer_source
    assert "gui_design_securecrt_session_manager_route" in renderer_source
    assert "gui_design_securecrt_session_manager_filter_route" in renderer_source
    assert "gui_design_securecrt_sftp_tab_route" in renderer_source
    assert "gui_design_securecrt_sftp_browser_route" in renderer_source
    assert "draw_securecrt_sftp_browser" in renderer_source
    assert "route.session_manager_action_key" in renderer_source
    assert "route.active_tab_label" in renderer_source
    assert "filter_route.expected_query" in renderer_source
    assert "securecrt_sftp_tab_route.status_field_key" in renderer_source
    assert "securecrt_sftp_tab_route.transfer_state" in renderer_source
    assert "securecrt_sftp_browser_route.active_row_name" in renderer_source
    assert "securecrt_sftp_browser_route.action_key" in renderer_source
    assert "route.handler" in renderer_source
    assert "session-manager-filter-focus" in visual_metrics_source
    assert "session-manager-tree-root" in visual_metrics_source
    assert "session-manager-tree-selected-row" in visual_metrics_source
    assert "session-tree-connectors-inside-session-manager" in visual_metrics_source
    assert "securecrt-active-tab" in visual_metrics_source
    assert "command-window-input-focus" in visual_metrics_source
    assert "command-window-send-control" in visual_metrics_source
    assert "hosts-search-focus" in visual_metrics_source
    assert "active-west-tab" in visual_metrics_source
    assert "host-identity-sync-control" in visual_metrics_source
    assert "workflow-card-action-row" in visual_metrics_source
    assert "draw_securecrt_title_bar" in renderer_source
    assert "draw_securecrt_toolbar" in renderer_source
    assert "gui_design_securecrt_top_chrome" in renderer_source
    assert "draw_termius_hosts_chrome" in renderer_source
    assert "draw_termius_host_identity_strip" in renderer_source
    assert "strip.static_cell_gap" in renderer_source
    assert "gui_design_termius_hosts_chrome" in renderer_source
    assert "gui_design_termius_sync_route" in renderer_source
    assert "gui_design_termius_host_selection_route" in renderer_source
    assert "gui_design_termius_port_forward_route" in renderer_source
    assert "gui_design_termius_snippet_route" in renderer_source
    assert "gui_design_termius_files_browser_route" in renderer_source
    assert "sync_route.hosts_action_key" in renderer_source
    assert "sync_route.identity_field_key" in renderer_source
    assert "host_route.active_tab_label" in renderer_source
    assert "host_route.identity_field_key" in renderer_source
    assert "port_forward_route.identity_field_key" in renderer_source
    assert "port_forward_route.forward_value" in renderer_source
    assert "snippet_route.identity_field_key" in renderer_source
    assert "snippet_route.snippet_command" in renderer_source
    assert "snippet_route.action_label" in renderer_source
    assert "snippet_route.shortcut_sequence" in renderer_source
    assert "draw_termius_files_browser" in renderer_source
    assert "termius_files_browser_route.active_row_name" in renderer_source
    assert "termius_files_browser_route.action_key" in renderer_source
    assert "handle_termius_files_sync" in renderer_source
    assert "termius_files_browser_route.live_triggered_property" in renderer_source
    assert "gui_design_termius_header_chips" in renderer_source
    assert "check_live_securecrt_command_window" in live_checker_source
    assert "check_live_securecrt_session_manager_chrome" in live_checker_source
    assert "check_live_securecrt_top_chrome" in live_checker_source
    assert "check_securecrt_tree_icon_metadata" in live_checker_source
    assert "EXPECTED_SECURECRT_TREE_ICON_KEYS" in live_checker_source
    assert "securecrt-top-chrome" in live_checker_source
    assert "securecrt-tree-icons" in live_checker_source
    assert "securecrt-session-status-geometry" in live_checker_source
    assert "securecrt-session-manager-geometry" in live_checker_source
    assert "securecrt-session-manager-route" in live_checker_source
    assert "securecrt-session-manager-filter-route" in live_checker_source
    assert "check_live_securecrt_sftp_tab_route" in live_checker_source
    assert "EXPECTED_SECURECRT_SFTP_TAB_ROUTE" in live_checker_source
    assert "securecrt-sftp-tab-route" in live_checker_source
    assert "expected_securecrt_sftp_tab_route" in live_checker_source
    assert "check_live_securecrt_sftp_browser_route" in live_checker_source
    assert "check_securecrt_sftp_browser_live_action" in live_checker_source
    assert "EXPECTED_SECURECRT_SFTP_BROWSER_ROUTE" in live_checker_source
    assert "securecrt-sftp-browser-route" in live_checker_source
    assert "securecrt-sftp-browser-live-action-route" in live_checker_source
    assert "expected_securecrt_sftp_browser_route" in live_checker_source
    assert "route.live_triggered_property" in live_checker_source
    assert "secureCrtSessionManagerRenderSource" in live_checker_source
    assert "secureCrtSessionStatusLiveCellHeight" in live_checker_source
    assert "securecrt-command-window-geometry" in live_checker_source
    assert "securecrt-command-window-send-route" in live_checker_source
    assert "securecrt-command-window-live-send-route" in live_checker_source
    assert "EXPECTED_SECURECRT_COMMAND_WINDOW_SEND_ROUTE" in live_checker_source
    assert "check_securecrt_command_window_live_submission" in live_checker_source
    assert "handle_securecrt_command_window_send" in securecrt_source
    assert "secureCrtCommandRouteLiveSubmitted" in securecrt_source
    assert "secondary_signal" in renderer_source
    assert "secureCrtCommandRouteSecondarySignal" in securecrt_design_source
    assert "EXPECTED_SECURECRT_SESSION_MANAGER_ROUTE" in live_checker_source
    assert "EXPECTED_SECURECRT_SESSION_MANAGER_FILTER_ROUTE" in live_checker_source
    assert "expected_securecrt_session_manager_route" in live_checker_source
    assert "expected_securecrt_session_manager_filter_route" in live_checker_source
    assert "check_live_securecrt_session_manager_route" in live_checker_source
    assert "check_live_securecrt_session_manager_filter_route" in live_checker_source
    assert "expected_securecrt_command_window_send_route" in live_checker_source
    assert "secureCrtCommandLiveSendMinWidth" in live_checker_source
    assert "SecureCRT-style SFTP browser live action route" in docs_source
    assert "check_live_termius_hosts_chrome" in live_checker_source
    assert "termius-hosts-chrome" in live_checker_source
    assert "check_live_termius_header_chips" in live_checker_source
    assert "termius-host-identity-geometry" in live_checker_source
    assert "termiusHostIdentityLiveCellHeight" in live_checker_source
    assert "check_live_termius_sync_route" in live_checker_source
    assert "EXPECTED_TERMIUS_SYNC_ROUTE" in live_checker_source
    assert "expected_termius_sync_route" in live_checker_source
    assert "check_live_termius_host_selection_route" in live_checker_source
    assert "EXPECTED_TERMIUS_HOST_SELECTION_ROUTE" in live_checker_source
    assert "expected_termius_host_selection_route" in live_checker_source
    assert "check_live_termius_port_forward_route" in live_checker_source
    assert "EXPECTED_TERMIUS_PORT_FORWARD_ROUTE" in live_checker_source
    assert "termius-port-forward-route" in live_checker_source
    assert "expected_termius_port_forward_route" in live_checker_source
    assert "check_live_termius_snippet_route" in live_checker_source
    assert "check_termius_snippet_live_run" in live_checker_source
    assert "EXPECTED_TERMIUS_SNIPPET_ROUTE" in live_checker_source
    assert "termius-snippet-route" in live_checker_source
    assert "termius-snippet-live-run-route" in live_checker_source
    assert "route.live_triggered_property" in live_checker_source
    assert "expected_termius_snippet_route" in live_checker_source
    assert "check_live_termius_files_browser_route" in live_checker_source
    assert "check_termius_files_sync_live_action" in live_checker_source
    assert "EXPECTED_TERMIUS_FILES_BROWSER_ROUTE" in live_checker_source
    assert "termius-files-browser-route" in live_checker_source
    assert "termius-files-browser-live-sync-route" in live_checker_source
    assert "expected_termius_files_browser_route" in live_checker_source
    assert "draw_termius_session_workflow" in renderer_source
    assert "SecureCRT-style Session Manager route" in docs_source
    assert "SecureCRT-style Session Manager filter route" in docs_source
    assert "SecureCRT-style SFTP tab route" in docs_source
    assert "SecureCRT-style SFTP browser route" in docs_source
    assert "Termius-style port-forward route" in docs_source
    assert "Termius-style snippet route" in docs_source
    assert "Termius-style snippet live run route" in docs_source
    assert "Termius-style files browser route" in docs_source
    assert "Termius-style files browser live sync route" in docs_source
    assert "Termius-style host-selection route" in docs_source


def test_gui_parity_tracks_live_product_workflow_cards() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    product_workspace_source = Path("src/remote_ops_workspace/gui_product_workspace.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "securecrt": "securecrt.live-workflow-cards",
        "termius": "termius.live-workflow-cards",
        "remmina": "remmina.live-workflow-cards",
        "mremoteng": "mremoteng.live-workflow-cards",
    }
    for preset_id, requirement_id in expected.items():
        requirement_ids = {item["id"] for item in criteria["presets"][preset_id]["requirements"]}
        assert requirement_id in requirement_ids
    assert "GUI_DESIGN_WORKFLOW_CARDS" in design_source
    assert "gui_design_workflow_cards" in design_source
    assert "build_product_workflow_evidence" in product_workspace_source
    assert "productWorkflowEvidence" in product_workspace_source
    assert "check_live_workflow_cards" in live_checker_source


def test_gui_parity_tracks_non_moba_reference_state_contracts() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    product_workspace_source = Path("src/remote_ops_workspace/gui_product_workspace.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "securecrt": "securecrt.reference-state",
        "termius": "termius.reference-state",
        "remmina": "remmina.reference-state",
        "mremoteng": "mremoteng.reference-state",
    }
    for preset_id, requirement_id in expected.items():
        requirement_ids = {item["id"] for item in criteria["presets"][preset_id]["requirements"]}
        assert requirement_id in requirement_ids
        assert requirement_id in criteria["presets"][preset_id]["dimension_coverage"]["connected_session_behavior"]
        assert requirement_id in criteria["presets"][preset_id]["dimension_coverage"]["status_bars"]

    assert "GUI_DESIGN_REFERENCE_STATES" in design_source
    assert "GuiProductReferenceState" in design_source
    assert "build_product_reference_state_evidence" in product_workspace_source
    assert "productReferenceStateItem" in product_workspace_source
    assert "draw_product_reference_state" in renderer_source
    assert "check_live_reference_state" in live_checker_source


def test_gui_parity_tracks_non_moba_product_identity_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    product_workspace_source = Path("src/remote_ops_workspace/gui_product_workspace.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "securecrt": "securecrt.product-identity-route",
        "termius": "termius.product-identity-route",
        "remmina": "remmina.product-identity-route",
        "mremoteng": "mremoteng.product-identity-route",
    }
    for preset_id, requirement_id in expected.items():
        requirement_ids = {item["id"] for item in criteria["presets"][preset_id]["requirements"]}
        assert requirement_id in requirement_ids
        assert requirement_id in criteria["presets"][preset_id]["dimension_coverage"]["navigation"]
        assert requirement_id in criteria["presets"][preset_id]["dimension_coverage"]["tabs"]
        assert requirement_id in criteria["presets"][preset_id]["dimension_coverage"]["session_trees"]
        assert requirement_id in criteria["presets"][preset_id]["dimension_coverage"]["connected_session_behavior"]
        assert requirement_id in criteria["presets"][preset_id]["dimension_coverage"]["status_bars"]
        assert requirement_id in criteria["presets"][preset_id]["dimension_coverage"]["interaction_states"]

    assert "GuiProductIdentityRoute" in design_source
    assert "gui_design_product_identity_route" in design_source
    assert "tree-tab-reference-status-workspace-identity" in design_source
    assert "productIdentityRouteKey" in product_workspace_source
    assert "productIdentityActiveTab" in product_workspace_source
    assert "productIdentityStatusSegments" in product_workspace_source
    assert "gui_design_product_identity_route" in renderer_source
    assert "product_identity_route.active_tab_label" in renderer_source
    assert "product_identity_route.status_segments" in renderer_source
    assert "EXPECTED_PRODUCT_IDENTITY_ROUTES" in live_checker_source
    assert "product-identity-route" in live_checker_source
    assert "expected_product_identity_route" in live_checker_source
    assert "product identity route" in docs_source


def test_gui_parity_tracks_reference_tab_activation_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    tabs_source = Path("src/remote_ops_workspace/gui_workspace_tabs.py").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "securecrt": "securecrt.reference-tab-activation-route",
        "termius": "termius.reference-tab-activation-route",
        "remmina": "remmina.reference-tab-activation-route",
        "mremoteng": "mremoteng.reference-tab-activation-route",
    }
    dimension_keys = ["layout", "navigation", "tabs", "connected_session_behavior", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetReferenceTabRoute" in design_source
    assert "PRODUCT_REFERENCE_TAB_PRESET_IDS" in design_source
    assert "gui_design_preset_reference_tab_route" in design_source
    assert "reference-profile-tab-can-be-active-surface" in design_source
    assert "presetReferenceTabActivatedLabel" in preset_properties_source
    assert "presetReferenceTabReturnedHomeLabel" in preset_properties_source
    assert "find_tab_by_label" in tabs_source
    assert "preset_reference_tab_route" in renderer_source
    assert "reference_tab_route.active_tab_label" in renderer_source
    assert "reference_tab_route.home_tab_label" in renderer_source
    assert "EXPECTED_PRESET_REFERENCE_TAB_ROUTES" in live_checker_source
    assert "check_live_preset_reference_tab_route" in live_checker_source
    assert "expected_preset_reference_tab_route" in live_checker_source
    assert "reference tab activation route" in docs_source


def test_gui_parity_tracks_reference_tab_chrome_evidence_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    reference_tabs_source = Path("src/remote_ops_workspace/gui_reference_tabs.py").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "securecrt": "securecrt.reference-tab-chrome-evidence-route",
        "termius": "termius.reference-tab-chrome-evidence-route",
        "remmina": "remmina.reference-tab-chrome-evidence-route",
        "mremoteng": "mremoteng.reference-tab-chrome-evidence-route",
    }
    dimension_keys = ["layout", "navigation", "tabs", "connected_session_behavior", "spacing", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetReferenceTabChromeRoute" in design_source
    assert "gui_design_preset_reference_tab_chrome_route" in design_source
    assert "active-reference-tab-chrome-evidence" in design_source
    assert "presetReferenceTabChromeTooltip" in preset_properties_source
    assert "apply_reference_tab_chrome_route_to_terminal_tab" in reference_tabs_source
    assert "preset_reference_tab_chrome_route" in renderer_source
    assert "reference_tab_chrome_route.expected_tooltip" in renderer_source
    assert "EXPECTED_PRESET_REFERENCE_TAB_CHROME_ROUTES" in live_checker_source
    assert "check_live_preset_reference_tab_chrome_route" in live_checker_source
    assert "reference-tab-chrome-evidence-route" in live_checker_source
    assert "expected_preset_reference_tab_chrome_route" in live_checker_source
    assert "reference tab chrome evidence route" in docs_source


def test_gui_parity_tracks_reference_status_bar_evidence_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    reference_tabs_source = Path("src/remote_ops_workspace/gui_reference_tabs.py").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "securecrt": "securecrt.reference-status-bar-evidence-route",
        "termius": "termius.reference-status-bar-evidence-route",
        "remmina": "remmina.reference-status-bar-evidence-route",
        "mremoteng": "mremoteng.reference-status-bar-evidence-route",
    }
    dimension_keys = ["tabs", "connected_session_behavior", "status_bars", "spacing", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetReferenceStatusBarRoute" in design_source
    assert "gui_design_preset_reference_status_bar_route" in design_source
    assert "active-reference-status-bar-evidence" in design_source
    assert "presetReferenceStatusSegments" in preset_properties_source
    assert "apply_reference_status_bar_route_to_terminal_tab" in reference_tabs_source
    assert "preset_reference_status_bar_route" in renderer_source
    assert "reference_status_route.expected_status_segments" in renderer_source
    assert "EXPECTED_PRESET_REFERENCE_STATUS_BAR_ROUTES" in live_checker_source
    assert "check_live_preset_reference_status_bar_route" in live_checker_source
    assert "reference-status-bar-evidence-route" in live_checker_source
    assert "expected_preset_reference_status_bar_route" in live_checker_source
    assert "reference status-bar evidence route" in docs_source


def test_gui_parity_tracks_product_keyboard_shortcut_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    gui_source = Path("src/remote_ops_workspace/gui.py").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "mobaxterm": "moba.keyboard-shortcut-route",
        "securecrt": "securecrt.keyboard-shortcut-route",
        "termius": "termius.keyboard-shortcut-route",
        "remmina": "remmina.keyboard-shortcut-route",
        "mremoteng": "mremoteng.keyboard-shortcut-route",
    }
    dimension_keys = ["navigation", "tabs", "toolbars", "connected_session_behavior", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetKeyboardShortcutRoute" in design_source
    assert "gui_design_preset_keyboard_shortcut_route" in design_source
    assert "product-preset-keyboard-shortcuts" in design_source
    assert "presetKeyboardShortcutCapturedSequences" in preset_properties_source
    assert "create_keyboard_shortcuts" in gui_source
    assert "preset_keyboard_shortcut_route" in renderer_source
    assert "keyboard_shortcut_route.expected_sequences" in renderer_source
    assert "EXPECTED_PRESET_KEYBOARD_SHORTCUT_ROUTES" in live_checker_source
    assert "check_live_preset_keyboard_shortcut_route" in live_checker_source
    assert "preset-keyboard-shortcut-route" in live_checker_source
    assert "expected_preset_keyboard_shortcut_route" in live_checker_source
    assert "preset keyboard shortcut route" in docs_source


def test_gui_parity_tracks_product_command_surface_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    gui_source = Path("src/remote_ops_workspace/gui.py").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "mobaxterm": "moba.command-surface-route",
        "securecrt": "securecrt.command-surface-route",
        "termius": "termius.command-surface-route",
        "remmina": "remmina.command-surface-route",
        "mremoteng": "mremoteng.command-surface-route",
    }
    dimension_keys = ["navigation", "tabs", "toolbars", "connected_session_behavior", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetCommandSurfaceRoute" in design_source
    assert "gui_design_preset_command_surface_route" in design_source
    assert "product-preset-command-surface-route" in design_source
    assert "presetCommandSurfaceCapturedKeys" in preset_properties_source
    assert "apply_command_surface_route_for_design" in gui_source
    assert "presetCommandSurfaceCapturedStates" in preset_properties_source
    assert "preset_command_surface_route" in renderer_source
    assert "command_surface_route.expected_action_keys" in renderer_source
    assert "EXPECTED_PRESET_COMMAND_SURFACE_ROUTES" in live_checker_source
    assert "check_live_preset_command_surface_route" in live_checker_source
    assert "preset-command-surface-route" in live_checker_source
    assert "expected_preset_command_surface_route" in live_checker_source
    assert "preset command surface route" in docs_source


def test_gui_parity_tracks_product_command_surface_visual_metrics() -> None:
    metrics = json.loads(Path("configs/gui_visual_metrics.json").read_text(encoding="utf-8"))
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    visual_checker_source = Path("scripts/check_gui_visual_metrics.py").read_text(encoding="utf-8")

    expected_regions = {
        "mobaxterm": {
            "command-surface-active-sessions",
            "command-surface-games-status",
            "command-surface-checked-sftp-rail",
        },
        "securecrt": {
            "command-surface-active-connect",
            "command-surface-checked-sftp",
            "command-surface-disabled-delete",
        },
        "termius": {
            "command-surface-active-connect",
            "command-surface-checked-vault",
            "command-surface-disabled-remove",
        },
        "remmina": {
            "command-surface-active-connect",
            "command-surface-checked-transfer",
            "command-surface-disabled-delete",
        },
        "mremoteng": {
            "top-toolbar-active-open",
            "top-toolbar-checked-external",
            "top-toolbar-disabled-delete",
        },
    }
    expected_topology = {
        "mobaxterm": {
            "command-surface-active-sessions-inside-ribbon",
            "command-surface-games-status-inside-ribbon",
            "command-surface-checked-sftp-rail-inside-moba-rail",
        },
        "securecrt": {
            "command-surface-active-connect-inside-toolbar",
            "command-surface-checked-sftp-inside-toolbar",
            "command-surface-disabled-delete-inside-toolbar",
        },
        "termius": {
            "command-surface-active-connect-inside-toolbar",
            "command-surface-checked-vault-inside-toolbar",
            "command-surface-disabled-remove-inside-toolbar",
        },
        "remmina": {
            "command-surface-active-connect-inside-toolbar",
            "command-surface-checked-transfer-inside-toolbar",
            "command-surface-disabled-delete-inside-toolbar",
        },
        "mremoteng": {
            "top-open-active-inside-toolbar",
            "top-external-checked-inside-toolbar",
            "top-delete-disabled-inside-toolbar",
        },
    }

    for preset_id, region_ids in expected_regions.items():
        preset_metrics = metrics["presets"][preset_id]
        measured_region_ids = {region["id"] for region in preset_metrics["regions"]}
        measured_topology_ids = {contract["id"] for contract in preset_metrics.get("topology", [])}

        assert region_ids <= measured_region_ids
        assert expected_topology[preset_id] <= measured_topology_ids

    assert "check_region" in visual_checker_source
    assert "check_topology_contract" in visual_checker_source
    assert "command-surface state visual metrics" in docs_source


def test_gui_parity_tracks_product_focus_interaction_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    interaction_source = Path("src/remote_ops_workspace/gui_interaction_states.py").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "mobaxterm": "moba.focus-interaction-route",
        "securecrt": "securecrt.focus-interaction-route",
        "termius": "termius.focus-interaction-route",
        "remmina": "remmina.focus-interaction-route",
        "mremoteng": "mremoteng.focus-interaction-route",
    }
    dimension_keys = ["navigation", "tabs", "sidebars", "toolbars", "connected_session_behavior", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetFocusInteractionRoute" in design_source
    assert "gui_design_preset_focus_interaction_route" in design_source
    assert "product-preset-focus-interaction-route" in design_source
    assert "presetFocusInteractionCapturedFocus" in preset_properties_source
    assert "apply_focus_interaction_route_for_design" in interaction_source
    assert "preset_focus_interaction_route" in renderer_source
    assert "focus_interaction_route.focused_control" in renderer_source
    assert "EXPECTED_PRESET_FOCUS_INTERACTION_ROUTES" in live_checker_source
    assert "check_live_preset_focus_interaction_route" in live_checker_source
    assert "preset-focus-interaction-route" in live_checker_source
    assert "expected_preset_focus_interaction_route" in live_checker_source
    assert "preset focus interaction route" in docs_source


def test_gui_parity_tracks_product_home_search_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    design_activation_source = Path("src/remote_ops_workspace/gui_design_activation.py").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "mobaxterm": "moba.home-search-route",
        "securecrt": "securecrt.home-search-route",
        "termius": "termius.home-search-route",
        "remmina": "remmina.home-search-route",
        "mremoteng": "mremoteng.home-search-route",
    }
    dimension_keys = ["navigation", "tabs", "sidebars", "toolbars", "connected_session_behavior", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetHomeSearchRoute" in design_source
    assert "gui_design_preset_home_search_route" in design_source
    assert "product-preset-home-search-entry-route" in design_source
    assert "presetHomeSearchCapturedPlaceholder" in preset_properties_source
    assert "apply_home_search_route_for_design" in design_activation_source
    assert "preset_home_search_route" in renderer_source
    assert "home_search_route.placeholder_text" in renderer_source
    assert "EXPECTED_PRESET_HOME_SEARCH_ROUTES" in live_checker_source
    assert "check_live_preset_home_search_route" in live_checker_source
    assert "preset-home-search-route" in live_checker_source
    assert "expected_preset_home_search_route" in live_checker_source
    assert "preset home search route" in docs_source


def test_gui_parity_tracks_reference_session_action_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    reference_tabs_source = Path("src/remote_ops_workspace/gui_reference_tabs.py").read_text(encoding="utf-8")
    tabs_source = Path("src/remote_ops_workspace/gui_workspace_tabs.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "securecrt": "securecrt.reference-session-actions-route",
        "termius": "termius.reference-session-actions-route",
        "remmina": "remmina.reference-session-actions-route",
        "mremoteng": "mremoteng.reference-session-actions-route",
    }
    dimension_keys = ["navigation", "tabs", "connected_session_behavior", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetReferenceSessionActionRoute" in design_source
    assert "gui_design_preset_reference_session_action_route" in design_source
    assert "active-reference-session-actions" in design_source
    assert "sessionTabContextActionKey" in tabs_source
    assert "apply_reference_session_action_route_to_terminal_tab" in reference_tabs_source
    assert "preset_reference_session_action_route" in renderer_source
    assert "reference_session_action_route.expected_action_keys" in renderer_source
    assert "EXPECTED_PRESET_REFERENCE_SESSION_ACTION_ROUTES" in live_checker_source
    assert "check_live_preset_reference_session_action_route" in live_checker_source
    assert "reference-session-actions-route" in live_checker_source
    assert "expected_preset_reference_session_action_route" in live_checker_source
    assert "reference session action route" in docs_source


def test_gui_parity_tracks_reference_surface_evidence_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    reference_tabs_source = Path("src/remote_ops_workspace/gui_reference_tabs.py").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "securecrt": "securecrt.reference-surface-evidence-route",
        "termius": "termius.reference-surface-evidence-route",
        "remmina": "remmina.reference-surface-evidence-route",
        "mremoteng": "mremoteng.reference-surface-evidence-route",
    }
    dimension_keys = ["layout", "panes", "tabs", "connected_session_behavior", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetReferenceSurfaceRoute" in design_source
    assert "gui_design_preset_reference_surface_route" in design_source
    assert "active-reference-tab-surface-evidence" in design_source
    assert "presetReferenceSurfaceActualCommand" in preset_properties_source
    assert "presetReferenceSurfaceActualOutput" in preset_properties_source
    assert "apply_reference_surface_route_to_terminal_tab" in reference_tabs_source
    assert "preset_reference_surface_route" in renderer_source
    assert "reference_surface_route.command_target_fragment" in renderer_source
    assert "EXPECTED_PRESET_REFERENCE_SURFACE_ROUTES" in live_checker_source
    assert "check_live_preset_reference_surface_route" in live_checker_source
    assert "reference-surface-evidence-route" in live_checker_source
    assert "expected_preset_reference_surface_route" in live_checker_source
    assert "reference surface evidence route" in docs_source


def test_gui_parity_tracks_reference_control_evidence_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    reference_tabs_source = Path("src/remote_ops_workspace/gui_reference_tabs.py").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    terminal_source = Path("src/remote_ops_workspace/gui_terminal.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "securecrt": "securecrt.reference-control-evidence-route",
        "termius": "termius.reference-control-evidence-route",
        "remmina": "remmina.reference-control-evidence-route",
        "mremoteng": "mremoteng.reference-control-evidence-route",
    }
    dimension_keys = ["layout", "panes", "toolbars", "connected_session_behavior", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetReferenceControlRoute" in design_source
    assert "gui_design_preset_reference_control_route" in design_source
    assert "active-reference-tab-terminal-controls" in design_source
    assert "terminalActionKey" in terminal_source
    assert "presetReferenceControlCapturedActionKeys" in preset_properties_source
    assert "apply_reference_control_route_to_terminal_tab" in reference_tabs_source
    assert "preset_reference_control_route" in renderer_source
    assert "reference_control_route.action_keys" in renderer_source
    assert "EXPECTED_PRESET_REFERENCE_CONTROL_ROUTES" in live_checker_source
    assert "check_live_preset_reference_control_route" in live_checker_source
    assert "reference-control-evidence-route" in live_checker_source
    assert "expected_preset_reference_control_route" in live_checker_source
    assert "reference control evidence route" in docs_source


def test_gui_parity_tracks_reference_input_evidence_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    reference_tabs_source = Path("src/remote_ops_workspace/gui_reference_tabs.py").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "securecrt": "securecrt.reference-input-evidence-route",
        "termius": "termius.reference-input-evidence-route",
        "remmina": "remmina.reference-input-evidence-route",
        "mremoteng": "mremoteng.reference-input-evidence-route",
    }
    dimension_keys = ["layout", "panes", "connected_session_behavior", "spacing", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetReferenceInputRoute" in design_source
    assert "gui_design_preset_reference_input_route" in design_source
    assert "active-reference-tab-terminal-input" in design_source
    assert "presetReferenceInputEnabled" in preset_properties_source
    assert "apply_reference_input_route_to_terminal_tab" in reference_tabs_source
    assert "preset_reference_input_route" in renderer_source
    assert "reference_input_route.placeholder_text" in renderer_source
    assert "EXPECTED_PRESET_REFERENCE_INPUT_ROUTES" in live_checker_source
    assert "check_live_preset_reference_input_route" in live_checker_source
    assert "reference-input-evidence-route" in live_checker_source
    assert "expected_preset_reference_input_route" in live_checker_source
    assert "reference input evidence route" in docs_source


def test_gui_parity_tracks_reference_transcript_evidence_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    reference_tabs_source = Path("src/remote_ops_workspace/gui_reference_tabs.py").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "securecrt": "securecrt.reference-transcript-evidence-route",
        "termius": "termius.reference-transcript-evidence-route",
        "remmina": "remmina.reference-transcript-evidence-route",
        "mremoteng": "mremoteng.reference-transcript-evidence-route",
    }
    dimension_keys = ["layout", "panes", "connected_session_behavior", "density", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetReferenceTranscriptRoute" in design_source
    assert "gui_design_preset_reference_transcript_route" in design_source
    assert "active-reference-tab-terminal-transcript" in design_source
    assert "presetReferenceTranscriptCommandEcho" in preset_properties_source
    assert "apply_reference_transcript_route_to_terminal_tab" in reference_tabs_source
    assert "preset_reference_transcript_route" in renderer_source
    assert "reference_transcript_route.required_fragments" in renderer_source
    assert "EXPECTED_PRESET_REFERENCE_TRANSCRIPT_ROUTES" in live_checker_source
    assert "check_live_preset_reference_transcript_route" in live_checker_source
    assert "reference-transcript-evidence-route" in live_checker_source
    assert "expected_preset_reference_transcript_route" in live_checker_source
    assert "reference transcript evidence route" in docs_source


def test_gui_parity_tracks_preset_selection_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "mobaxterm": "moba.preset-selection-route",
        "securecrt": "securecrt.preset-selection-route",
        "termius": "termius.preset-selection-route",
        "remmina": "remmina.preset-selection-route",
        "mremoteng": "mremoteng.preset-selection-route",
    }
    dimension_keys = [
        "layout",
        "navigation",
        "tabs",
        "sidebars",
        "toolbars",
        "connected_session_behavior",
        "status_bars",
        "interaction_states",
    ]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetSelectionRoute" in design_source
    assert "gui_design_preset_selection_route" in design_source
    assert "selector-to-toolbar-sidebar-tabs-status-workspace" in design_source
    assert "presetSelectionRouteKey" in preset_properties_source
    assert "presetSelectionRouteHomeTabLabel" in preset_properties_source
    assert "presetSelectionRouteStatusSegments" in preset_properties_source
    assert "gui_design_preset_selection_route" in renderer_source
    assert "preset_selection_route" in renderer_source
    assert "selection_route.home_tab_label" in renderer_source
    assert "selection_route.status_segments" in renderer_source
    assert "EXPECTED_PRESET_SELECTION_ROUTES" in live_checker_source
    assert "preset-selection-route" in live_checker_source
    assert "expected_preset_selection_route" in live_checker_source
    assert "preset-selection route" in docs_source


def test_gui_parity_tracks_preset_catalog_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "mobaxterm": "moba.preset-catalog-route",
        "securecrt": "securecrt.preset-catalog-route",
        "termius": "termius.preset-catalog-route",
        "remmina": "remmina.preset-catalog-route",
        "mremoteng": "mremoteng.preset-catalog-route",
    }
    dimension_keys = ["layout", "navigation", "toolbars", "interaction_states"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetCatalogRoute" in design_source
    assert "gui_design_preset_catalog_route" in design_source
    assert "preset-catalog-to-design-selector-options" in design_source
    assert "presetCatalogRouteOptionIds" in preset_properties_source
    assert "presetCatalogRouteProductPresetIds" in preset_properties_source
    assert "presetCatalogRouteDefaultPresetId" in preset_properties_source
    assert "gui_design_preset_catalog_route" in renderer_source
    assert "preset_catalog_route" in renderer_source
    assert "catalog_route.option_ids" in renderer_source
    assert "catalog_route.option_labels" in renderer_source
    assert "EXPECTED_PRESET_CATALOG_ROUTE" in live_checker_source
    assert "preset-catalog-route" in live_checker_source
    assert "expected_preset_catalog_route" in live_checker_source
    assert "design selector catalog" in docs_source


def test_gui_parity_tracks_preset_visual_signatures() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "mobaxterm": "moba.visual-signature",
        "securecrt": "securecrt.visual-signature",
        "termius": "termius.visual-signature",
        "remmina": "remmina.visual-signature",
        "mremoteng": "mremoteng.visual-signature",
    }
    dimension_keys = ["layout", "tabs", "sidebars", "toolbars", "status_bars", "density", "spacing"]
    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirement_ids = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirement_ids
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetVisualSignature" in design_source
    assert "gui_design_preset_visual_signature" in design_source
    assert "preset-palette-density-to-live-static-style" in design_source
    assert "presetVisualSignatureDensity" in preset_properties_source
    assert "presetVisualSignaturePalette" in preset_properties_source
    assert "presetVisualSignatureRenderSource" in preset_properties_source
    assert "gui_design_preset_visual_signature" in renderer_source
    assert "preset_visual_signature" in renderer_source
    assert "visual_signature.palette_items" in renderer_source
    assert "visual_signature.terminal_accent_color" in renderer_source
    assert "EXPECTED_PRESET_VISUAL_SIGNATURES" in live_checker_source
    assert "preset-visual-signature" in live_checker_source
    assert "expected_preset_visual_signature" in live_checker_source
    assert "visual signature contract" in docs_source


def test_gui_parity_tracks_preset_isolation_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "mobaxterm": "moba.preset-isolation-route",
        "securecrt": "securecrt.preset-isolation-route",
        "termius": "termius.preset-isolation-route",
        "remmina": "remmina.preset-isolation-route",
        "mremoteng": "mremoteng.preset-isolation-route",
    }
    dimension_keys = [
        "layout",
        "navigation",
        "tabs",
        "sidebars",
        "toolbars",
        "connected_session_behavior",
        "interaction_states",
    ]

    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirements = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirements
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetIsolationRoute" in design_source
    assert "gui_design_preset_isolation_route" in design_source
    assert "active-preset-visible-hidden-widget-isolation" in design_source
    assert "presetIsolationVisibleObjects" in preset_properties_source
    assert "presetIsolationHiddenObjects" in preset_properties_source
    assert "presetIsolationRenderSource" in preset_properties_source
    assert "preset_isolation_route" in renderer_source
    assert "isolation_route.visible_objects" in renderer_source
    assert "isolation_route.hidden_objects" in renderer_source
    assert "EXPECTED_PRESET_ISOLATION_ROUTES" in live_checker_source
    assert "preset-isolation-route" in live_checker_source
    assert "expected_preset_isolation_route" in live_checker_source
    assert "preset isolation route" in docs_source


def test_gui_parity_tracks_preset_transition_routes() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)
    docs_source = Path("docs/GUI_DESIGN.md").read_text(encoding="utf-8")
    preset_properties_source = Path("src/remote_ops_workspace/gui_preset_properties.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    live_checker_source = Path("scripts/check_real_gui_render.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    expected = {
        "mobaxterm": "moba.preset-transition-route",
        "securecrt": "securecrt.preset-transition-route",
        "termius": "termius.preset-transition-route",
        "remmina": "remmina.preset-transition-route",
        "mremoteng": "mremoteng.preset-transition-route",
    }
    dimension_keys = [
        "layout",
        "navigation",
        "tabs",
        "sidebars",
        "toolbars",
        "connected_session_behavior",
        "interaction_states",
    ]

    for preset_id, requirement_id in expected.items():
        preset = criteria["presets"][preset_id]
        requirements = {item["id"] for item in preset["requirements"]}
        assert requirement_id in requirements
        for dimension_key in dimension_keys:
            assert requirement_id in preset["dimension_coverage"][dimension_key]

    assert "GuiPresetTransitionRoute" in design_source
    assert "gui_design_preset_transition_route" in design_source
    assert "selector-style-switch-resets-inactive-product-chrome" in design_source
    assert "presetTransitionFromPresetIds" in preset_properties_source
    assert "presetTransitionResetObjects" in preset_properties_source
    assert "presetTransitionRenderSource" in preset_properties_source
    assert "preset_transition_route" in renderer_source
    assert "transition_route.from_preset_ids" in renderer_source
    assert "transition_route.reset_objects" in renderer_source
    assert "EXPECTED_PRESET_TRANSITION_ROUTES" in live_checker_source
    assert "preset-transition-route" in live_checker_source
    assert "expected_preset_transition_route" in live_checker_source
    assert "preset transition route" in docs_source


def test_gui_parity_tracks_product_specific_interaction_states() -> None:
    checker = _load_checker()
    criteria = checker.load_json(checker.CRITERIA_PATH)

    expected = {
        "mobaxterm": "moba.interaction-states",
        "securecrt": "securecrt.interaction-states",
        "termius": "termius.interaction-states",
        "remmina": "remmina.interaction-states",
        "mremoteng": "mremoteng.interaction-states",
    }
    for preset_id, requirement_id in expected.items():
        requirement_ids = {item["id"] for item in criteria["presets"][preset_id]["requirements"]}
        assert requirement_id in requirement_ids
    securecrt_interaction = next(
        item for item in criteria["presets"]["securecrt"]["requirements"] if item["id"] == "securecrt.interaction-states"
    )
    termius_interaction = next(
        item for item in criteria["presets"]["termius"]["requirements"] if item["id"] == "termius.interaction-states"
    )
    remmina_interaction = next(
        item for item in criteria["presets"]["remmina"]["requirements"] if item["id"] == "remmina.interaction-states"
    )
    mremoteng_interaction = next(
        item for item in criteria["presets"]["mremoteng"]["requirements"] if item["id"] == "mremoteng.interaction-states"
    )
    assert "configs/gui_visual_metrics.json" in securecrt_interaction["source_tokens"]
    assert "scripts/check_gui_visual_metrics.py" in securecrt_interaction["source_tokens"]
    assert "command-window-send-control" in securecrt_interaction["source_tokens"]["configs/gui_visual_metrics.json"]
    assert "configs/gui_visual_metrics.json" in termius_interaction["source_tokens"]
    assert "scripts/check_gui_visual_metrics.py" in termius_interaction["source_tokens"]
    assert "host-identity-sync-control" in termius_interaction["source_tokens"]["configs/gui_visual_metrics.json"]
    assert "configs/gui_visual_metrics.json" in remmina_interaction["source_tokens"]
    assert "scripts/check_gui_visual_metrics.py" in remmina_interaction["source_tokens"]
    assert "transfer-toolbar-checked" in remmina_interaction["source_tokens"]["configs/gui_visual_metrics.json"]
    assert "configs/gui_visual_metrics.json" in mremoteng_interaction["source_tokens"]
    assert "scripts/check_gui_visual_metrics.py" in mremoteng_interaction["source_tokens"]
    assert "document-filter-focus" in mremoteng_interaction["source_tokens"]["configs/gui_visual_metrics.json"]


def test_live_and_static_renderers_share_interaction_state_copy() -> None:
    interaction_source = Path("src/remote_ops_workspace/gui_interaction_states.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")
    visual_checker_source = Path("scripts/check_gui_visual_metrics.py").read_text(encoding="utf-8")
    visual_metrics_source = Path("configs/gui_visual_metrics.json").read_text(encoding="utf-8")

    assert "GUI_DESIGN_INTERACTION_STATES" in design_source
    assert "gui_design_interaction_state" in interaction_source
    assert "configure_interaction_states_for_design" in interaction_source
    assert "interaction_button_colors" in renderer_source
    assert "selected_tree_label" in renderer_source
    assert "check_color_anchor" in visual_checker_source
    assert "check_line_anchor" in visual_checker_source
    assert "check_topology_contract" in visual_checker_source
    assert "session-filter-focus-outline" in visual_metrics_source
    assert "active-tab-focus-outline" in visual_metrics_source
    assert "command-window-input-focus-outline" in visual_metrics_source
    assert "host-search-focus-outline" in visual_metrics_source
    assert "active-west-tab-focus-outline" in visual_metrics_source
    assert "vault-toolbar-checked-border" in visual_metrics_source
    assert "identity-sync-control-fill" in visual_metrics_source
    assert "profile-filter-focus-outline" in visual_metrics_source
    assert "active-viewer-tab-focus-top" in visual_metrics_source
    assert "transfer-toolbar-checked-outline" in visual_metrics_source
    assert "viewer-fit-control-glyph" in visual_metrics_source
    assert "document-filter-focus-outline" in visual_metrics_source
    assert "document-external-tool-checked-outline" in visual_metrics_source
    assert "active-document-tab-focus-top" in visual_metrics_source
    assert "rdp-fit-glyph" in visual_metrics_source


def test_live_and_static_renderers_share_status_bar_copy() -> None:
    chrome_source = Path("src/remote_ops_workspace/gui_window_chrome.py").read_text(encoding="utf-8")
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")
    design_source = Path("src/remote_ops_workspace/gui_designs.py").read_text(encoding="utf-8")

    assert "GUI_DESIGN_STATUS_COPY" in design_source
    assert "configure_status_bar_for_design" in chrome_source
    assert "gui_design_status_segments" in renderer_source


def test_termius_preview_renderer_uses_vertical_tabs() -> None:
    renderer_source = Path("scripts/render_gui_design_previews.py").read_text(encoding="utf-8")

    assert "preset.tab_position == \"west\"" in renderer_source
    assert "draw_vertical_tabs" in renderer_source


def _load_checker():
    path = Path("scripts/check_gui_parity.py")
    spec = importlib.util.spec_from_file_location("check_gui_parity_script", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module
