from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest


def test_non_gui_type_gate_rejects_any_gui_error() -> None:
    checker = _load_checker()
    output = "\n".join(
        [
            "src/remote_ops_workspace/gui.py:10: error: first [union-attr]",
            "src\\remote_ops_workspace\\gui.py:20: error: second [attr-defined]",
            "Found 2 errors in 1 file (checked 49 source files)",
        ]
    )

    errors, gui_errors = checker.check_mypy_output(output, 1)

    assert gui_errors == 2
    assert errors == ["GUI type errors increased from the 0-error baseline to 2"]


def test_non_gui_type_gate_checks_each_modern_host_platform() -> None:
    checker = _load_checker()

    assert checker.MYPY_PLATFORMS == ("linux", "win32", "darwin")


def test_non_gui_type_gate_rejects_error_outside_gui() -> None:
    checker = _load_checker()
    output = "src/remote_ops_workspace/storage.py:10: error: unsafe type [arg-type]"

    errors, gui_errors = checker.check_mypy_output(output, 1)

    assert gui_errors == 0
    assert errors == ["non-GUI production type error reported in src/remote_ops_workspace/storage.py"]


def test_non_gui_type_gate_rejects_gui_regression() -> None:
    checker = _load_checker()
    # The baseline is enforced at zero: any GUI-module error, on top of the
    # non-GUI modules, must fail the gate.
    output = "src/remote_ops_workspace/gui.py:10: error: regression [union-attr]"

    errors, gui_errors = checker.check_mypy_output(output, 1)

    assert gui_errors == 1
    assert errors == [
        "GUI type errors increased from the 0-error baseline to 1"
    ]
    assert checker.GUI_ERROR_BASELINE == 0


def test_non_gui_type_gate_rejects_unparseable_mypy_failure() -> None:
    checker = _load_checker()

    errors, gui_errors = checker.check_mypy_output("mypy: configuration failed", 2)

    assert gui_errors == 0
    assert errors == [
        "mypy execution failed with exit 2",
    ]


def test_type_gate_reports_the_cause_of_startup_failure(monkeypatch, capsys):
    checker = _load_checker()
    monkeypatch.setattr(checker.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(
        checker.subprocess, "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(
            cmd, 1, stdout="", stderr="Traceback\nImportError: dependency unavailable\n"
        ),
    )
    assert checker.main() == 1
    errors = capsys.readouterr().err
    assert "non-GUI type gate [win32]: ImportError: dependency unavailable" in errors
    assert "Traceback" not in errors


def test_non_gui_type_gate_accepts_fully_clean_source() -> None:
    checker = _load_checker()

    assert checker.check_mypy_output("Success: no issues found", 0) == ([], 0)


@pytest.mark.parametrize("package_environment", ["default", "path", "symlink"])
def test_type_gate_uses_configured_dependency_interpreter_for_every_target(
    monkeypatch, tmp_path, capsys, package_environment,
) -> None:
    checker = _load_checker()
    package_python = tmp_path / "type environment" / "python"
    if package_environment == "symlink":
        package_python.parent.mkdir()
        target = tmp_path / "base-python"
        target.touch()
        try:
            package_python.symlink_to(target)
        except (NotImplementedError, OSError):
            pytest.skip("test host cannot create a Python symlink")
    if package_environment != "default":
        monkeypatch.setenv("ROW_MYPY_PYTHON", str(package_python))
    else:
        monkeypatch.delenv("ROW_MYPY_PYTHON", raising=False)
    monkeypatch.setattr(checker.importlib.util, "find_spec", lambda _name: object())
    commands = []

    def run(argv, **kwargs):
        assert kwargs["cwd"] == checker.ROOT
        commands.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="Success: no issues found", stderr="")

    monkeypatch.setattr(checker.subprocess, "run", run)

    assert checker.main() == 0
    assert [cmd[cmd.index("--platform") + 1] for cmd in commands] == ["linux", "win32", "darwin"]
    for cmd in commands:
        assert cmd[:4] == [sys.executable, "-m", "mypy", "src"]
        if package_environment != "default":
            assert cmd[-2:] == ["--python-executable", str(package_python.absolute())]
        else:
            assert "--python-executable" not in cmd
    assert "non-GUI production type gate passed" in capsys.readouterr().out


def _load_checker():
    path = Path("scripts/check_non_gui_types.py")
    spec = importlib.util.spec_from_file_location("check_non_gui_types", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module
