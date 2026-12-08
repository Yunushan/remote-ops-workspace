from __future__ import annotations

import os
from dataclasses import replace

import pytest

from remote_ops_workspace.layouts import Layout, LayoutPane
from remote_ops_workspace.models import Profile
from remote_ops_workspace.profile_importers import ProfileImportResult


@pytest.fixture
def gui_window(monkeypatch, tmp_path):
    pytest.importorskip("PyQt6")
    if "QT_QPA_PLATFORM" not in os.environ:
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("ROW_HOME", str(tmp_path / "row-home"))
    from remote_ops_workspace.gui import create_main_window

    app, window = create_main_window(["gui-dialog-classes"], show=False)
    yield app, window
    window.close()
    app.processEvents()


@pytest.mark.parametrize(
    ("preset", "new_title", "edit_title"),
    [("mobaxterm", "New session", "Edit session"), ("mremoteng", "New connection", "Connection properties")],
)
def test_reference_profile_dialog_groups_controls_and_preserves_saved_settings(gui_window, preset, new_title, edit_title):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QGroupBox, QToolButton

    app, window = gui_window
    window.set_design_preset(preset)
    original = Profile(name="Fixture", protocol="ssh", host="fixture.example.invalid", group="Operations")
    window.store.add(original)
    new_dialog = window.create_profile_dialog()
    try:
        assert new_dialog.windowTitle() == new_title
        assert new_dialog.fields["protocol"].accessibleName() == "Protocol"
        assert "selected protocol" in new_dialog.preset_button.toolTip()
        if preset == "mobaxterm":
            assert list(new_dialog.fields)[:2] == ["protocol", "name"]
            assert [new_dialog.profile_tabs.tabText(i) for i in range(new_dialog.profile_tabs.count())] == [
                "Advanced", "Terminal", "Network", "Bookmark",
            ]
            rdp = new_dialog.findChild(QToolButton, "mobaSessionProtocol-rdp")
            basic = new_dialog.findChild(QGroupBox, "mobaSessionBasic")
            assert new_dialog.findChild(QToolButton, "mobaSessionProtocol-ssh").isChecked()
            assert basic.isAncestorOf(new_dialog.fields["host"])
            QTest.keyClick(rdp, Qt.Key.Key_Space)
            assert rdp.isChecked() and new_dialog.fields["protocol"].currentText() == "rdp"
            assert basic.title() == "Basic RDP settings"
            assert new_dialog.fields["port"].placeholderText() == "3389"
            new_dialog.fields["protocol"].setCurrentText("sftp")
            assert new_dialog.findChild(QToolButton, "mobaSessionProtocol-sftp").isChecked()
            assert not rdp.isChecked()
            new_dialog.show_validation_error("Invalid tunnel")
            assert new_dialog.profile_tabs.currentWidget() is new_dialog.fields["tunnels"].parentWidget()
        else:
            sections = new_dialog.findChildren(QGroupBox, "connectionPropertySection")
            assert [group.title() for group in sections] == ["Display", "Connection", "Protocol", "Advanced"]
            assert new_dialog.fields["host"].parentWidget().title() == "Connection"
        new_dialog.show()
        app.processEvents()
        new_dialog.fields["name"].setText("New fixture")
        new_dialog.fields["host"].setText("new.example.invalid")
        new_dialog.fields["port"].setText("invalid")
        new_dialog.submit()
        assert "Port must be an integer" in new_dialog.validation_error.text()
        assert new_dialog.focusWidget() is new_dialog.fields["port"]
        if preset == "mobaxterm":
            new_dialog.fields["name"].clear()
            new_dialog.fields["port"].clear()
            new_dialog.submit()
            assert new_dialog.profile().name == "new.example.invalid"
        new_dialog.reject()
    finally:
        new_dialog.deleteLater()

    edit_dialog = window.create_profile_dialog(original)
    try:
        assert edit_dialog.windowTitle() == edit_title
        assert edit_dialog.profile() == original
        edit_dialog.show()
        app.processEvents()
        edit_dialog.fields["host"].setText("unsaved.example.invalid")
        QTest.keyClick(edit_dialog, Qt.Key.Key_Escape)
        assert not edit_dialog.isVisible()
        assert window.store.get(original.name, resolve=False) == original
    finally:
        edit_dialog.deleteLater()


def test_moba_protocol_picker_without_window_icon_provider(gui_window):
    from PyQt6.QtWidgets import QToolButton

    from remote_ops_workspace.gui_dialogs import ProfileDialog

    _app, window = gui_window
    services = window.create_profile_dialog().services
    dialog = ProfileDialog(parent=window, services=services, presentation="mobaxterm")
    try:
        shell = dialog.findChild(QToolButton, "mobaSessionProtocol-local-shell")
        shell.click()
        assert shell.isChecked() and dialog.fields["port"].placeholderText() == ""
        dialog.submit()
        assert "profile name is required" in dialog.validation_error.text()
    finally:
        dialog.deleteLater()


@pytest.mark.parametrize("protocol", ["ssh1", "sshv1"])
def test_legacy_protocol_choices_explain_required_security_opt_ins(gui_window, protocol):
    from PyQt6.QtCore import Qt

    _app, window = gui_window
    dialog = window.create_profile_dialog()
    try:
        choices = dialog.fields["protocol"]
        index = choices.findText(protocol)
        assert index >= 0
        warning = choices.itemData(index, Qt.ItemDataRole.ToolTipRole)
        for required in (
            "allow_insecure_sshv1=true",
            "legacy_target=windows-xp-32",
            "windows-xp-64",
            "allow_legacy_crypto=true",
            "isolated legacy systems",
        ):
            assert required in warning
    finally:
        dialog.deleteLater()


def test_window_factories_keep_module_class_identity_across_windows(gui_window) -> None:
    from remote_ops_workspace.gui import create_main_window
    from remote_ops_workspace.gui_dialogs import (
        LayoutDialog,
        ProfileDialog,
        ProfileImportPreviewDialog,
    )

    app, first = gui_window
    _app, second = create_main_window(["gui-dialog-classes-second"], show=False)
    result = ProfileImportResult("row", [Profile(name="host", protocol="ssh", host="example.invalid")])
    try:
        for window in (first, second):
            dialogs = [
                window.create_profile_dialog(),
                window.create_layout_dialog(),
                window.create_profile_import_preview_dialog("profiles.json", result),
            ]
            assert [type(dialog) for dialog in dialogs] == [ProfileDialog, LayoutDialog, ProfileImportPreviewDialog]
            assert all(dialog.parentWidget() is window for dialog in dialogs)
            for dialog in dialogs:
                dialog.deleteLater()
    finally:
        second.close()
        app.processEvents()


@pytest.mark.parametrize("with_warnings", [False, True])
def test_direct_dialogs_use_injected_screen_services_and_literal_preview(gui_window, with_warnings) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QLabel, QTextEdit, QTreeWidget

    from remote_ops_workspace.gui_dialogs import (
        LayoutDialog,
        ProfileDialog,
        ProfileImportPreviewDialog,
    )

    app, window = gui_window
    factory_dialog = window.create_profile_dialog()
    sizes = []
    clamped = []

    def size_dialog(dialog, parent, **bounds):
        sizes.append((dialog, parent, bounds))
        dialog.resize(bounds["maximum_width"], bounds["maximum_height"])

    services = replace(factory_dialog.services, size_for_screen=size_dialog, clamp_to_screen=clamped.append)
    profile = Profile(name="<b>literal host</b>", protocol="ssh", host="literal.example.invalid")
    layout = Layout(name="two panes", orientation="horizontal", panes=[LayoutPane(command="echo first"), LayoutPane(command="echo second")])
    result = ProfileImportResult("row", [profile], ["<b>literal warning</b>"] if with_warnings else [])
    dialogs = [
        ProfileDialog(profile, window, services=services),
        LayoutDialog(layout, window, services=services),
        ProfileImportPreviewDialog("<b>literal source</b>.json", result, window, services=services),
    ]
    try:
        assert [(parent, bounds["maximum_width"], bounds["maximum_height"]) for _dialog, parent, bounds in sizes] == [
            (window, 560, 720), (window, 560, 660), (window, 660, 480),
        ]
        assert clamped == []
        for dialog in dialogs:
            dialog.show()
            app.processEvents()
        assert clamped == dialogs
        assert dialogs[0].profile() == profile
        assert dialogs[1].workspace_layout() == layout
        preview = dialogs[2]
        label = preview.findChild(QLabel, "profileImportSource")
        assert label is not None
        assert label.textFormat() == Qt.TextFormat.PlainText
        assert "<b>literal source</b>.json" in label.text()
        tree = preview.findChild(QTreeWidget, "profileImportPreview")
        assert tree is not None
        assert tree.topLevelItem(0).text(0) == profile.name
        warnings = preview.findChild(QTextEdit, "profileImportWarnings")
        if with_warnings:
            assert warnings is not None
            assert warnings.toPlainText() == "warning: <b>literal warning</b>"
        else:
            assert warnings is None
    finally:
        for dialog in [factory_dialog, *dialogs]:
            dialog.close()
            dialog.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("native_title_ignored", [False, True])
def test_confirmation_seam_has_safe_default_and_literal_text(gui_window, monkeypatch, native_title_ignored) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QMessageBox

    _app, window = gui_window
    observed = []
    answers = iter([QMessageBox.StandardButton.No.value, QMessageBox.StandardButton.Yes.value])
    requested_titles = {}
    set_window_title = QMessageBox.setWindowTitle

    def record_title(dialog, title):
        # Qt ignores QMessageBox window titles on macOS; verify the setter call.
        requested_titles[dialog] = title
        set_window_title(dialog, title)

    def answer(dialog):
        observed.append((requested_titles[dialog], dialog.text(), dialog.textFormat(), dialog.standardButton(dialog.defaultButton()), dialog.standardButtons()))
        return next(answers)

    monkeypatch.setattr(QMessageBox, "setWindowTitle", record_title)
    if native_title_ignored:
        monkeypatch.setattr(QMessageBox, "windowTitle", lambda _dialog: "")
    monkeypatch.setattr(QMessageBox, "exec", answer)
    for expected in (False, True):
        assert window.confirm_action("Remove profile", "Remove <b>literal profile</b>?") is expected
    assert observed == [
        ("Remove profile", "Remove <b>literal profile</b>?", Qt.TextFormat.PlainText, QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No),
    ] * 2
