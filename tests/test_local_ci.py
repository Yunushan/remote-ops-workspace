from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import local_ci


def test_quick_gate_runs_full_lint_and_fast_contracts_without_fetching(monkeypatch):
    monkeypatch.setattr(local_ci, "changed_paths", lambda _: pytest.fail("unexpected diff"))
    steps = local_ci.build_steps("quick", "unused")
    assert steps[0].command == [sys.executable, "-m", "ruff", "check", "src", "tests", "scripts"]
    assert [step.command[1] for step in steps[1:-1]] == [
        "scripts/check_repository_cleanup.py",
        "scripts/check_docs.py",
        "scripts/check_security_polish.py",
    ]
    assert steps[-1].command[1:5] == ["-m", "pytest", "-q", "-x"]
    for name in (
        "test_local_ci",
        "test_ci_workflow",
        "test_workflow_action_pins",
        "test_catalogue_source_manifest",
        "test_command_safety",
    ):
        assert f"tests/{name}.py" in steps[-1].command
    assert "-r tests/fixtures/ci-fast.txt" in Path("requirements-dev.txt").read_text()


@pytest.mark.parametrize("version", ["missing", "0.1"])
def test_quick_gate_explains_missing_or_different_tools(monkeypatch, capsys, version):
    def lookup(name):
        if version == "missing":
            raise local_ci.metadata.PackageNotFoundError(name)
        return version

    monkeypatch.setattr(local_ci.metadata, "version", lookup)
    assert local_ci.main([]) == 2
    assert "python -m pip install -r tests/fixtures/ci-fast.txt" in capsys.readouterr().err


def test_quick_exits_on_first_failure(monkeypatch):
    monkeypatch.setattr(local_ci, "check_tools", lambda: True)
    monkeypatch.setattr(local_ci, "valid_workflow_syntax", lambda _: True)
    attempted = []

    def fail(command, **kwargs):
        attempted.append(command)
        raise subprocess.CalledProcessError(7, command)

    monkeypatch.setattr(local_ci.verify.subprocess, "run", fail)
    assert local_ci.main([]) == 7
    assert len(attempted) == 1


def test_yaml_check_catches_colon_in_plain_command_before_push(tmp_path, capsys):
    pytest.importorskip("yaml", reason="The fast job installs the YAML parser")
    path = tmp_path / "example.yml"
    path.write_text("run: pip install --only-binary=:all: pytest\n")
    assert not local_ci.valid_workflow_syntax(tmp_path)
    assert "example.yml" in capsys.readouterr().err
    path.write_text('run: pip install --only-binary=":all:" pytest\n')
    assert local_ci.valid_workflow_syntax(tmp_path)


def test_regression_includes_local_edits_and_new_files(tmp_path, monkeypatch):
    monkeypatch.setattr(local_ci, "ROOT", tmp_path)
    for key in os.environ:
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "local-test")
    git("config", "user.name", "CI Test")
    git("config", "user.email", "ci@example.invalid")
    git("config", "commit.gpgsign", "false")
    git("config", "core.hooksPath", "no-hooks")
    for name in ("old.py", "changed.py", "staged.py"):
        (tmp_path / name).write_text("base\n")
    git("add", ".")
    git("commit", "-qm", "base")
    git("branch", "comparison")
    git("mv", "old.py", "renamed.py")
    git("commit", "-qm", "rename")
    (tmp_path / "changed.py").write_text("working directory\n")
    (tmp_path / "staged.py").write_text("index\n")
    git("add", "staged.py")
    (tmp_path / "new file.py").write_text("new\n")
    assert local_ci.changed_paths("comparison") == {
        "old.py",
        "renamed.py",
        "changed.py",
        "staged.py",
        "new file.py",
    }


def test_regression_diff_only_adds_to_desktop_smoke(monkeypatch):
    def changed(base):
        assert base == "base"
        return {
            "docs/VERIFYING.md",
            "src/remote_ops_workspace/profile_importers.py",
            "scripts/check_versioned_unsigned_release_workflow.py",
            "tests/test_vault.py",
            ".github/workflows/ci.yml",
        }

    monkeypatch.setattr(local_ci, "changed_paths", changed)
    monkeypatch.setenv("QT_QPA_PLATFORM", "windows")
    steps = local_ci.build_steps("regression", "base")
    assert "--require-extra" in steps[-2].command
    assert steps[-1].env["QT_QPA_PLATFORM"] == "offscreen"
    assert os.environ["QT_QPA_PLATFORM"] == "windows"
    tests = steps[-1].command[5:]
    assert tests == sorted(set(tests))
    assert set(local_ci.DESKTOP_TESTS) <= set(tests)
    assert not set(local_ci.FAST_TESTS).intersection(tests)
    assert {
        "tests/test_profile_importers.py",
        "tests/test_profile_importers_edges.py",
        "tests/test_versioned_unsigned_release_workflow.py",
        "tests/test_vault.py",
        "tests/test_native_candidate_workflow.py",
    } <= set(tests)


@pytest.mark.parametrize(
    "path",
    [
        "pyproject.toml",
        "tests/conftest.py",
        "tests/test_deleted.py",
        "scripts/unknown.py",
        "src/remote_ops_workspace/__init__.py",
        "tests/test_one.py::test_partial.py",
    ],
)
def test_regression_falls_back_to_all_tests_for_unknown_changes(path):
    assert local_ci.regression_tests({path, "README.md"}) == ["tests"]


def test_regression_missing_ref_falls_back_to_all_tests(monkeypatch):
    def missing(base):
        raise subprocess.CalledProcessError(128, ["git", "rev-parse"])

    monkeypatch.setattr(local_ci, "changed_paths", missing)
    assert local_ci.build_steps("regression", "missing")[-1].command[-1] == "tests"
    assert set(local_ci.regression_tests(set())) == set(local_ci.DESKTOP_TESTS)


def test_full_profile_cannot_be_narrowed(monkeypatch):
    monkeypatch.setattr(local_ci, "changed_paths", lambda _: pytest.fail("unexpected diff"))
    steps = local_ci.build_steps("full", "unused")
    assert steps[-1].command == [sys.executable, "scripts/verify.py", "--production-quality"]
    with pytest.raises(SystemExit) as exc:
        local_ci.main(["full", "--base", "HEAD"])
    assert exc.value.code == 2


def test_native_windows_render_uses_its_own_platform_default(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.setattr(local_ci, "changed_paths", lambda _: set())
    full = local_ci.build_steps("full", "unused")
    regression = local_ci.build_steps("regression", "unused")
    for step in [*full, regression[-2]]:
        assert "QT_QPA_PLATFORM" not in step.env
    assert regression[-1].env["QT_QPA_PLATFORM"] == "offscreen"


def test_git_shell_does_not_shadow_windows_batch_utilities(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(local_ci, "changed_paths", lambda _: {"Makefile"})
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    git_path = str(tmp_path / "Git" / "usr" / "bin")
    monkeypatch.setenv("PATH", git_path)
    for profile in ("quick", "regression", "full"):
        step = local_ci.build_steps(profile, "unused")[-1]
        assert step.env["PATH"].split(os.pathsep) == [str(tmp_path / "System32"), git_path]
    assert os.environ["PATH"] == git_path
