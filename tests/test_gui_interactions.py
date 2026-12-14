from __future__ import annotations

import importlib.util
import sys
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest


def _load_checker():
    path = Path(__file__).resolve().parents[1] / "scripts" / "check_gui_interactions.py"
    spec = importlib.util.spec_from_file_location("check_gui_interactions", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_split_sftp_attachment_survives_a_late_listing_result() -> None:
    checker = _load_checker()
    panel = object()
    state = SimpleNamespace(target="example.invalid", remote_path="/work", ssh_connection_key="session")
    dock = SimpleNamespace(session_panel=panel, state=SimpleNamespace(**vars(state)))
    bar = SimpleNamespace(text="", currentMessage=lambda: bar.text)
    expected = "SFTP attached to example.invalid at /work"
    result = "SFTP refresh failed: Connection closed"
    window = SimpleNamespace(
        tabs=SimpleNamespace(currentWidget=lambda: panel),
        moba_left_stack=SimpleNamespace(currentWidget=lambda: dock),
        moba_connected_dock=dock,
        statusBar=lambda: bar,
        open_moba_sftp_same_parameters=partial(setattr, bar, "text", expected),
    )

    def check(on_events):
        return checker.check_split_sftp_attachment(window, on_events, panel, state, state.target)

    passed, detail = check(partial(setattr, bar, "text", result))
    assert passed
    assert detail["attachment_message"] == expected
    assert detail["status_after_events"] == result
    assert bar.text == result
    # The correct message alone must never certify an attachment to a different dock or folder.
    for obj, attr, wrong in (
        (window.tabs, "currentWidget", lambda: object()),
        (window.moba_left_stack, "currentWidget", lambda: object()),
        (dock, "session_panel", object()),
        (dock.state, "target", "other.invalid"),
        (dock.state, "remote_path", "/wrong"),
        (dock.state, "ssh_connection_key", "another-session"),
        (window, "moba_connected_dock", None),
    ):
        original = getattr(obj, attr)
        assert not check(partial(setattr, obj, attr, wrong))[0]
        setattr(obj, attr, original)
    window.open_moba_sftp_same_parameters = partial(setattr, bar, "text", "no attachment")
    assert not check(partial(setattr, bar, "text", expected))[0]


def test_gui_interaction_gate_inventories_every_visible_toolbar_command() -> None:
    checker = _load_checker()

    assert checker.PRODUCT_KEYS == (
        "refresh",
        "new",
        "import",
        "edit",
        "remove",
        "connect",
        "files",
        "queue",
        "dry-run",
        "doctor",
        "split-h",
        "split-v",
    )
    assert checker.LAYOUT_KEYS == ("new-layout", "edit-layout", "remove-layout", "open-layout")
    assert len(checker.MOBA_KEYS) == 12
    assert len(checker.MENU_OPERATIONS) == 24
    assert tuple(checker.PRODUCT_CALLBACK_CONTRACTS) == checker.PRODUCT_KEYS
    assert tuple(checker.LAYOUT_CALLBACK_CONTRACTS) == checker.LAYOUT_KEYS
    assert tuple(checker.MOBA_CALLBACK_CONTRACTS) == checker.MOBA_KEYS
    assert tuple(checker.MENU_CALLBACK_CONTRACTS) == tuple(
        (family, key) for family, key, _operation in checker.MENU_OPERATIONS
    )
    assert ("securecrt", "script", "script-status") in checker.MENU_OPERATIONS
    assert ("mremoteng", "tools", "external-tools-status") in checker.MENU_OPERATIONS
    assert len(checker.SUPPORTED_WINDOW_SIZES) == 5
    assert checker.SUPPORTED_WINDOW_SIZES[0] == (1024, 768)
    assert (1180, 720) in checker.SUPPORTED_WINDOW_SIZES
    assert checker.RESPONSIVENESS_SAMPLE_COUNT == 20
    assert checker.RESPONSIVENESS_BUDGETS_MS == {
        "qt-event-loop-roundtrip": {"p95": 100.0, "maximum": 500.0},
        "workspace-terminal-tab-switch": {"p95": 250.0, "maximum": 1000.0},
        "profile-tree-filter": {"p95": 250.0, "maximum": 1000.0},
        "terminal-transcript-append": {"p95": 400.0, "maximum": 1500.0},
    }


def test_gui_interaction_gate_runs_on_linux_native_windows_and_python315_ci() -> None:
    workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )

    assert workflow.count("scripts/check_gui_interactions.py --require-pyqt6") == 3
    assert "gui-interactions-windows:" in workflow
    assert "runs-on: windows-2025-vs2026" in workflow
    assert 'QT_QPA_PLATFORM: "windows"' in workflow
    assert 'QT_QPA_PLATFORM: "offscreen"' in workflow


def test_gui_interaction_gate_defaults_to_host_native_qt_platform() -> None:
    checker = _load_checker()

    assert checker.configure_qt_platform_environment({}, system_platform="win32") == "windows"
    assert checker.configure_qt_platform_environment({}, system_platform="darwin") == "cocoa"
    assert checker.configure_qt_platform_environment({}, system_platform="linux") == "offscreen"
    explicit = {"QT_QPA_PLATFORM": "minimal"}
    assert (
        checker.configure_qt_platform_environment(explicit, system_platform="win32")
        == "minimal"
    )


def test_gui_interaction_window_size_accepts_host_clamping_above_minimum() -> None:
    checker = _load_checker()

    assert checker.window_size_is_acceptable((1028, 749), (1920, 1080), (469, 298))
    assert not checker.window_size_is_acceptable((468, 749), (1920, 1080), (469, 298))
    assert not checker.window_size_is_acceptable((1921, 1080), (1920, 1080), (469, 298))


def test_gui_interaction_responsive_bounds_reject_clipping_and_overlap() -> None:
    checker = _load_checker()
    container = {"x": 0, "y": 0, "width": 100, "height": 40}
    contained = [
        {"id": "first", "x": 0, "y": 0, "width": 50, "height": 20},
        {"id": "second", "x": 50, "y": 0, "width": 50, "height": 20},
    ]
    clipped = [{"id": "clipped", "x": 90, "y": 0, "width": 20, "height": 20}]

    assert checker.validate_responsive_bounds("proof", contained, container) == []
    assert checker.validate_responsive_bounds(
        "proof", contained, container, horizontal_only=True
    ) == []
    assert any(
        "outside the horizontal viewport" in error
        for error in checker.validate_responsive_bounds(
            "proof", clipped, container, horizontal_only=True
        )
    )
    assert any(
        "overlaps" in error
        for error in checker.validate_responsive_bounds(
            "proof",
            [
                {"id": "first", "x": 0, "y": 0, "width": 60, "height": 20},
                {"id": "second", "x": 50, "y": 0, "width": 50, "height": 20},
            ],
            container,
        )
    )


def test_gui_interaction_latency_summary_uses_nearest_rank_percentiles() -> None:
    checker = _load_checker()

    summary = checker.summarize_latency_samples_ms([10.0, 1.0, 5.0, 20.0, 2.0])

    assert summary == {
        "sample_count": 5,
        "minimum_ms": 1.0,
        "p50_ms": 5.0,
        "p95_ms": 20.0,
        "maximum_ms": 20.0,
        "samples_ms": [10.0, 1.0, 5.0, 20.0, 2.0],
    }
    with pytest.raises(ValueError, match="must not be empty"):
        checker.summarize_latency_samples_ms([])
    with pytest.raises(ValueError, match="finite non-negative"):
        checker.latency_percentile_ms([float("inf")], 95)


def test_gui_interaction_latency_budget_rejects_sustained_delay_and_freeze() -> None:
    checker = _load_checker()

    assert checker.latency_budget_errors(
        "proof", [10.0] * 20, p95_budget_ms=20.0, maximum_budget_ms=40.0
    ) == []
    errors = checker.latency_budget_errors(
        "proof",
        [10.0] * 18 + [30.0, 75.0],
        p95_budget_ms=20.0,
        maximum_budget_ms=40.0,
    )

    assert any("p95 30.0 ms exceeds 20.0 ms" in error for error in errors)
    assert any("maximum 75.0 ms exceeds 40.0 ms" in error for error in errors)


def test_gui_interaction_gate_records_release_blocking_responsiveness_evidence() -> None:
    checker = (
        Path(__file__).resolve().parents[1] / "scripts" / "check_gui_interactions.py"
    ).read_text(encoding="utf-8")

    assert '"responsiveness_budgets_ms": RESPONSIVENESS_BUDGETS_MS' in checker
    assert '"responsiveness_metrics": responsiveness_metrics' in checker
    assert (
        '"responsiveness_metrics_by_preset": responsiveness_metrics_by_preset' in checker
    )
    assert "responsiveness_metrics_by_preset[preset_id] = measure_responsiveness(" in checker
    assert "responsiveness_metrics_by_preset.get(preset_ids[-1], {})" in checker
    for metric in (
        "qt-event-loop-roundtrip",
        "workspace-terminal-tab-switch",
        "profile-tree-filter",
        "terminal-transcript-append",
    ):
        assert checker.count(f'"{metric}"') >= 2
    assert "terminal-incremental-render-stays-at-bottom" in checker


def test_gui_interaction_manifest_records_fail_closed_font_render_evidence() -> None:
    checker = (
        Path(__file__).resolve().parents[1] / "scripts" / "check_gui_interactions.py"
    ).read_text(encoding="utf-8")

    assert '"font-render-preflight"' in checker
    assert '"capture_mode": capture_mode' in checker
    assert '"font_render_evidence": font_render_payload' in checker
    assert "validate_qt_font_render_evidence(font_render_evidence)" in checker
    assert "if font_render_errors:" in checker


def test_gui_interaction_evidence_snapshots_mutable_dispatch_details() -> None:
    checker = (
        Path(__file__).resolve().parents[1] / "scripts" / "check_gui_interactions.py"
    ).read_text(encoding="utf-8")

    assert 'record("product-click-dispatch", tuple(dispatched) == PRODUCT_KEYS, list(dispatched))' in checker
    assert 'record("layout-click-dispatch", tuple(dispatched) == LAYOUT_KEYS, list(dispatched))' in checker
    assert "detail_snapshot = copy.deepcopy(detail)" in checker
    assert '"qt_platform_plugin": QApplication.platformName()' in checker
    assert "interaction evidence was not produced" in checker
    assert "gui interaction debug" not in checker
    assert "TEMP_PROGRESS" not in checker
    assert 'window.set_design_preset("mobaxterm")' in checker
    assert "quick-connect-double-click-dispatches-once" in checker
    assert "find-control-preserves-second-split-pane-target" in checker
    assert "termius-search-return-does-not-trigger-snippet" in checker
    assert "wrapped-open-layout-rename-retargets-resize-persistence" in checker
    assert "moba-recovery-preserves-identity-path-and-dock" in checker
    assert "preset-cycle-replaces-tab-status-without-accumulation" in checker
    assert "moba-to-native-restores-quick-connect-base-tooltip" in checker
    assert "termius-filter-remains-applied-after-preset-round-trip" in checker
    assert "remmina-filter-remains-applied-after-preset-round-trip" in checker
    assert "nested-five-pane-duplicate-preserves-recursive-topology" in checker
    assert "tab-switch-refreshes-current-preset-runtime-status" in checker
    assert "split-preset-cycle-uses-stable-base-tooltip" in checker
    assert "securecrt-no-match-filter-clears-stale-selection" in checker
    assert "termius-no-match-filter-clears-stale-selection" in checker
    assert "mremoteng-no-match-filter-clears-stale-selection" in checker
    assert "moba-native-duplicate-preserves-identity-path-sftp-and-splits" in checker
    assert "record_minimum_size_preset_geometry" in checker
    assert "mobaxterm-welcome-horizontal-containment-1024x768" in checker
    assert "mobaxterm-telemetry-cells-non-overlap-1024x768" in checker
    assert "sidebar-mouse-resize-persists-through-chrome-refresh" in checker
    assert "compact-layout-controls-have-readable-contracts" in checker
    assert "duplicated-open-layout-rename-retargets-title-tooltip-and-binding" in checker
    for preset_id in ("securecrt", "termius", "remmina", "mremoteng"):
        assert f"recovery-{preset_id}-preserves-profile-and-sftp-tab-identity" in checker


def test_gui_policy_guards_every_profile_backed_execution_surface() -> None:
    package = Path(__file__).resolve().parents[1] / "src" / "remote_ops_workspace"
    lifecycle_source = (package / "gui_terminal_lifecycle.py").read_text(encoding="utf-8")
    profile_source = (package / "gui_profile_actions.py").read_text(encoding="utf-8")
    tab_source = (package / "gui_session_tabs.py").read_text(encoding="utf-8")
    layout_source = (package / "gui_layouts.py").read_text(encoding="utf-8")

    assert 'assert_profile_launch_allowed(profile, surface="gui")' in profile_source
    assert "sessions = self.layout_launch_sessions(layout)" in layout_source
    assert 'assert_profile_launch_allowed(profile, surface="gui")' in layout_source
    assert "self.open_terminal_tab(pane_plan, profile=profile)" in profile_source
    assert "pane = TerminalPane(plan, profile=profile)" in lifecycle_source
    assert "widget.plan,\n                profile=widget.profile," in tab_source
    assert "self.open_terminal_tab(\n                    plan,\n                    profile=profile," in tab_source
    dialog_source = (package / "gui_dialogs.py").read_text(encoding="utf-8")
    assert 'assert_profile_launch_allowed(self.profile, surface="gui")' in dialog_source
    for required in (
        "allow_insecure_sshv1=true",
        "legacy_target=windows-xp-32",
        "windows-xp-64",
        "allow_legacy_crypto=true",
        "isolated legacy systems",
    ):
        assert required in dialog_source


def test_gui_state_transitions_preserve_stable_identity_contracts() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "remote_ops_workspace"
        / "gui.py"
    ).read_text(encoding="utf-8")
    tab_source = (
        Path(__file__).resolve().parents[1] / "src" / "remote_ops_workspace" / "gui_session_tabs.py"
    ).read_text(encoding="utf-8")

    assert "tooltip = self.base_tab_tooltip(current_index) or title" in tab_source
    assert "_connected_session_panel_type = MobaConnectedSessionPanel" in source
    assert "if isinstance(widget, self._connected_session_panel_type):" in tab_source
    assert (
        "self.current_design_is_moba() and isinstance(widget, self._connected_session_panel_type)"
        not in tab_source
    )
    tree_source = Path(
        Path(__file__).resolve().parents[1] / "src" / "remote_ops_workspace" / "gui_profile_tree.py"
    ).read_text(encoding="utf-8")
    assert "if current is not None and not self.profile_tree_item_is_visible(current):" in tree_source
    assert "self.profile_list.setCurrentItem(None)" in tree_source
    assert "and plan.source == f\"profile:{profile.name}\"" in tab_source
    assert "and self.moba_connected_profile_supported(profile)" in tab_source
    layout_source = (
        Path(__file__).resolve().parents[1] / "src" / "remote_ops_workspace" / "gui_layouts.py"
    ).read_text(encoding="utf-8")
    assert "suffix.startswith((\" ·\", \":\", \" copy\"))" in layout_source
