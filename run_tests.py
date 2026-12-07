#!/usr/bin/env python3
"""Run every test module and report one summary.

The test modules are plain scripts: each one prints its own results and exits
non-zero on failure. That keeps them readable and dependency-free, but it means
there is no single entry point — this file is that entry point.

    python run_tests.py            # all modules
    python run_tests.py profit     # only modules whose name contains "profit"
    python run_tests.py -v         # show each module's full output
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def discover(pattern: str | None) -> list[Path]:
    files = sorted(ROOT.glob("test_*.py"))
    if pattern:
        files = [f for f in files if pattern.lower() in f.name.lower()]
    return files


def main(argv: list[str]) -> int:
    verbose = "-v" in argv or "--verbose" in argv
    pattern = next((a for a in argv if not a.startswith("-")), None)

    files = discover(pattern)
    if not files:
        print(f"no test modules matched {pattern!r}")
        return 1

    failures: list[tuple[str, str]] = []
    started = time.perf_counter()

    for path in files:
        t0 = time.perf_counter()
        result = subprocess.run(
            [sys.executable, path.name],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        elapsed = (time.perf_counter() - t0) * 1000
        status = "PASS" if result.returncode == 0 else "FAIL"
        print(f"  {status}  {path.name:<24} {elapsed:6.0f} ms")

        if verbose or result.returncode != 0:
            output = (result.stdout + result.stderr).strip()
            if output:
                for line in output.splitlines():
                    print(f"        {line}")
        if result.returncode != 0:
            failures.append((path.name, (result.stdout + result.stderr).strip()))

    total = (time.perf_counter() - started) * 1000
    print()
    if failures:
        print(f"{len(failures)} of {len(files)} modules failed  ({total:.0f} ms)")
        return 1
    print(f"all {len(files)} modules passed  ({total:.0f} ms)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
