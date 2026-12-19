"""Run the same standalone checks as CI, or opt into a local shared policy."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--shared-policy",
        action="store_true",
        help="use an independently installed lint-tool",
    )
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--all-files", action="store_true")
    parser.add_argument("--take", help="Comma-separated linter codes")
    parser.add_argument("--apply-patches", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("paths", nargs="*")
    args = parser.parse_args(argv)
    if not args.shared_policy:
        selected = (
            {name.upper() for name in args.take.split(",")}
            if args.take
            else {"RUFF", "MYPYSTRICT"}
        )
        if selected - {"RUFF", "MYPYSTRICT"}:
            parser.error("use --shared-policy for additional lint-tool adapters")
        paths = args.paths or ["src", "Testing/Python"]
        checks = []
        if args.init:
            checks.append(["pip", "install", "-r", "requirements-lint.txt"])
        else:
            if "RUFF" in selected:
                checks.append(
                    [
                        "ruff",
                        "check",
                        *(["--fix"] if args.apply_patches else []),
                        *paths,
                    ]
                )
            if "MYPYSTRICT" in selected:
                checks.append(
                    [
                        "mypy",
                        "--config-file",
                        "mypy-strict.ini",
                        "--exclude",
                        "^Testing/Python/(fixtures|golden|e2e)/",
                        *paths,
                    ]
                )
        status = 0
        for check in checks:
            command = [sys.executable, "-m", *check]
            print(subprocess.list2cmdline(command), flush=True)
            if not args.dry_run:
                status |= subprocess.run(command, cwd=ROOT, check=False).returncode
        return status

    flags = []
    if args.take:
        flags += ["--take", args.take]
    if args.init:
        flags.append("init")
    else:
        if args.all_files:
            flags.append("--all-files")
        if args.apply_patches:
            flags.append("--apply-patches")
        flags += args.paths
    command = [
        sys.executable,
        "-m",
        "lint_tool",
        "policy",
        "run",
        str(ROOT),
        "--",
        *flags,
    ]
    print("Running:", subprocess.list2cmdline(command), flush=True)
    return (
        0 if args.dry_run else subprocess.run(command, cwd=ROOT, check=False).returncode
    )


if __name__ == "__main__":
    raise SystemExit(main())
