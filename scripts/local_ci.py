"""Fast preflight, change-aware desktop regression, or complete local verification."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from importlib import metadata
from pathlib import Path, PurePosixPath

if __package__:
    from . import verify
else:
    import verify

ROOT = Path(__file__).resolve().parents[1]
FAST_REQUIREMENTS = ROOT / "tests/fixtures/ci-fast.txt"
FAST_TESTS = (
    "tests/test_local_ci.py",
    "tests/test_ci_workflow.py",
    "tests/test_workflow_action_pins.py",
    "tests/test_catalogue_source_manifest.py",
    "tests/test_command_safety.py",
)
DESKTOP_TESTS = (
    "tests/test_gui_smoke.py",
    "tests/test_gui_rdp.py",
    "tests/test_windows_rdp.py",
    "tests/test_gui_ssh_connection.py",
    "tests/test_gui_moba_sftp_edges.py",
    "tests/test_moba_connected.py",
    "tests/test_gui_terminal_io_edges.py",
    "tests/test_terminal_regressions.py",
    "tests/test_security_polish.py",
)


def check_tools() -> bool:
    """Fail early if the developer would lint with a different rule set."""
    for line in FAST_REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        package, expected = line.split("==")
        try:
            installed = metadata.version(package)
        except metadata.PackageNotFoundError:
            installed = "missing"
        if installed != expected:
            print(
                f"Expected {line}, found {installed}. Run "
                "python -m pip install -r tests/fixtures/ci-fast.txt",
                file=sys.stderr,
            )
            return False
    return True


def valid_workflow_syntax(directory: Path) -> bool:
    # Parse without constructing Python objects or evaluating Actions expressions.
    import yaml

    for path in sorted(directory.glob("*.y*ml")):
        try:
            document = yaml.compose(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        except (OSError, UnicodeError, yaml.YAMLError) as exc:
            print(f"{path.name}: {exc}", file=sys.stderr)
            return False
        if not isinstance(document, yaml.MappingNode):
            print(f"{path.name}: expected a workflow mapping", file=sys.stderr)
            return False
    return True


def changed_paths(base: str) -> set[str]:
    """Include branch, index, working tree and new files. Never fetch or switch refs."""

    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", *args], cwd=ROOT)

    commit = git("rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip()
    fork = git("merge-base", "HEAD", commit.decode("ascii")).strip().decode("ascii")
    tracked = git("diff", "--no-renames", "--name-only", "-z", fork, "--")
    new = git("ls-files", "-z", "--others", "--exclude-standard")
    return {os.fsdecode(path) for path in (tracked + new).split(b"\0") if path}


def regression_tests(paths: set[str]) -> list[str]:
    """Only narrow a local run for known changes. An unmapped input runs all tests."""
    selected = set(DESKTOP_TESTS)
    for name in sorted(paths):
        path = PurePosixPath(name)
        if path.suffix == ".md" and (path.parent == PurePosixPath(".") or name.startswith("docs/")):
            continue
        if path.parent == PurePosixPath(".github/workflows") and path.suffix in {".yml", ".yaml"}:
            matches = list((ROOT / "tests").glob("test_*workflow*.py"))
        elif (
            path.parent == PurePosixPath("tests")
            and path.match("test_*.py")
            and path.stem.isidentifier()
        ):
            matches = [ROOT / path] if (ROOT / path).is_file() else []
        elif (
            path.suffix == ".py"
            and path.parent in (PurePosixPath("scripts"), PurePosixPath("src/remote_ops_workspace"))
            and path.stem.isidentifier()
            and not path.stem.startswith("__")
        ):
            stem = path.stem.removeprefix("check_") if path.parent.name == "scripts" else path.stem
            matches = list((ROOT / "tests").glob(f"test_{stem}_*.py"))
            direct = ROOT / "tests" / f"test_{stem}.py"
            if direct.is_file():
                matches.append(direct)
        else:
            matches = []
        if not matches:
            print("Unmapped change, running the complete test suite.", flush=True)
            return ["tests"]
        selected.update(test.relative_to(ROOT).as_posix() for test in matches)
    # Avoid spawning an oversized command on Windows for broad test edits.
    if len(selected) > 64:
        return ["tests"]
    return sorted(selected.difference(FAST_TESTS))


def build_steps(profile: str, base: str) -> list[verify.VerifyStep]:
    python = sys.executable
    native_env = os.environ.copy()
    if sys.platform == "win32" and (system_root := os.environ.get("SystemRoot")):
        # Git for Windows prepends Unix utilities, including a different
        # find.exe. Batch checks must use the Windows system commands.
        native_env["PATH"] = os.pathsep.join(
            (str(Path(system_root) / "System32"), native_env.get("PATH") or os.defpath)
        )
    env = {**native_env, "QT_QPA_PLATFORM": "offscreen"}
    steps = []
    if profile != "full":
        steps.extend(
            [
                verify.VerifyStep(
                    "Ruff", [python, "-m", "ruff", "check", "src", "tests", "scripts"]
                ),
                verify.VerifyStep(
                    "Repository cleanup", [python, "scripts/check_repository_cleanup.py"]
                ),
                verify.VerifyStep("Documentation", [python, "scripts/check_docs.py"]),
                verify.VerifyStep(
                    "Security defaults", [python, "scripts/check_security_polish.py"]
                ),
                verify.VerifyStep(
                    "Fast tests", [python, "-m", "pytest", "-q", "-x", *FAST_TESTS], env
                ),
            ]
        )
    if profile == "quick":
        return steps
    # The Windows offscreen plugin can have zero fonts. Leave the native
    # render probe on its platform default; only pytest needs offscreen here.
    render_env = native_env if sys.platform == "win32" else env
    steps.append(
        verify.VerifyStep(
            "Desktop and security dependencies",
            [
                python,
                "scripts/check_optional_dependencies.py",
                "--require-extra",
                "desktop",
                "--require-extra",
                "security",
                "--require-extra",
                "dev",
            ],
            render_env,
        )
    )
    if profile == "full":
        steps.append(
            verify.VerifyStep(
                "Full verification", [python, "scripts/verify.py", "--production-quality"], render_env
            )
        )
    else:
        try:
            tests = regression_tests(changed_paths(base))
        except (OSError, subprocess.CalledProcessError):
            print("No usable Git comparison, running the complete test suite.", flush=True)
            tests = ["tests"]
        steps.append(
            verify.VerifyStep(
                "Regression tests",
                [python, "-m", "pytest", "-q", "-x", "--durations=5", *tests],
                env,
            )
        )
    return steps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "profile", choices=("quick", "regression", "full"), nargs="?", default="quick"
    )
    parser.add_argument(
        "--base", help="Local Git ref for regression selection (default origin/main)"
    )
    args = parser.parse_args(argv)
    if args.base is not None and args.profile != "regression":
        parser.error("--base only applies to regression")
    if not check_tools():
        return 2
    started = time.monotonic()
    if not valid_workflow_syntax(ROOT / ".github/workflows"):
        return 1
    result = verify.run_steps(build_steps(args.profile, args.base or "origin/main"))
    print(f"{args.profile} {'failed' if result else 'passed'} in {time.monotonic() - started:.1f}s")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
