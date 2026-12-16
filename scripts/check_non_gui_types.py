from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUI_MODULE = "src/remote_ops_workspace/gui.py"
# The GUI module is checked separately by the CI GUI-type job. Its non-GUI
# companions (gui_connected.py, gui_terminal.py, gui_processes.py) still carry
# pre-existing un-annotated callables, so this gate keeps its focus on the
# non-GUI production modules and must stay at zero there.
GUI_ERROR_BASELINE = 0
MYPY_PLATFORMS = ("linux", "win32", "darwin")
ERROR_RE = re.compile(r"^(?P<path>.*?):\d+(?::\d+)?: error:")


def check_mypy_output(output: str, returncode: int) -> tuple[list[str], int]:
    errors: list[str] = []
    paths: list[str] = []
    for line in output.splitlines():
        match = ERROR_RE.match(line)
        if match:
            paths.append(match.group("path").replace("\\", "/"))

    if returncode not in {0, 1}:
        errors.append(f"mypy execution failed with exit {returncode}")
    if returncode == 0 and paths:
        errors.append("mypy reported errors despite a successful exit")
    if returncode == 1 and not paths:
        errors.append("mypy failed without parseable source errors")

    unexpected = sorted({path for path in paths if path != GUI_MODULE})
    for path in unexpected:
        errors.append(f"non-GUI production type error reported in {path}")

    gui_errors = sum(path == GUI_MODULE for path in paths)
    if gui_errors > GUI_ERROR_BASELINE:
        errors.append(
            f"GUI type errors increased from the {GUI_ERROR_BASELINE}-error baseline to {gui_errors}"
        )
    return errors, gui_errors


def main() -> int:
    if importlib.util.find_spec("mypy") is None:
        print("non-GUI type gate: mypy is not installed", file=sys.stderr)
        return 2
    package_python = os.environ.get("ROW_MYPY_PYTHON")
    package_args: list[str] = []
    if package_python:
        # Python finds pyvenv.cfg relative to the virtualenv entry point.
        executable = str(Path(package_python).expanduser().absolute())
        package_args = ["--python-executable", executable]
        print(f"non-GUI production type gate dependency interpreter: {executable}", flush=True)
    results: list[str] = []
    failed = False
    for platform in MYPY_PLATFORMS:
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "mypy",
                "src",
                "--platform",
                platform,
                "--no-incremental",
                "--no-pretty",
                "--show-error-codes",
                *package_args,
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        output = "\n".join(part for part in (completed.stdout, completed.stderr) if part)
        errors, gui_errors = check_mypy_output(output, completed.returncode)
        results.append(f"{platform}={gui_errors}/{GUI_ERROR_BASELINE}")
        if not errors:
            continue
        failed = True
        for error in errors:
            print(f"non-GUI type gate [{platform}]: {error}", file=sys.stderr)
        # Import and startup failures have no file:line diagnostic. Preserve
        # the final exception instead of reporting only a generic exit code.
        if output.strip() and not any(ERROR_RE.match(line) for line in output.splitlines()):
            detail = output.strip().splitlines()[-1][:500]
            print(f"non-GUI type gate [{platform}]: {detail}", file=sys.stderr)
        for line in output.splitlines():
            match = ERROR_RE.match(line)
            if match and match.group("path").replace("\\", "/") != GUI_MODULE:
                print(f"non-GUI type gate [{platform}]: {line}", file=sys.stderr)
    if failed:
        return 1
    print("non-GUI production type gate passed; " + ", ".join(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
