#!/usr/bin/env python3
"""Fail when the app's Python version is pinned to different values.

The version sits in five places that Dependabot and people bump separately:
the ``FROM python:X.Y`` lines of ``app/Dockerfile``, ``python-version`` in the CI
workflows, ``python_version`` in ``app/mypy.ini`` and ``target-version`` in
``app/pyproject.toml``. A Dockerfile bump to 3.16 that leaves mypy and CI on 3.15
type-checks and tests a different Python from the one that ships, and nothing
fails.

Not checked: the repo-root ``ruff.toml``, whose lower ``target-version`` is deliberate
(dev.py, prod.py and scripts/ run on the host Python, see that file).
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (file glob, pattern whose groups are the major and minor parts, or one "3.15")
SOURCES = (
    (
        "app/Dockerfile",
        r"^FROM python:(\d+\.\d+)",
    ),
    (
        ".github/workflows/*.yml",
        r"python-version:\s*[\"']?(\d+\.\d+)",
    ),
    (
        "app/mypy.ini",
        r"^python_version\s*=\s*(\d+\.\d+)",
    ),
    ("app/pyproject.toml", r"^target-version\s*=\s*[\"']py(\d)(\d+)[\"']"),
)


def found() -> list[tuple[str, str]]:
    """Every (location, version) pin, versions normalised to ``major.minor``."""
    pins = []
    for pattern, regex in SOURCES:
        for path in sorted(ROOT.glob(pattern)):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                match = re.search(regex, line)
                if match:
                    version = ".".join(match.groups())
                    pins.append((f"{path.relative_to(ROOT)}:{number}", version))
    return pins


def main() -> int:
    pins = found()
    if not pins:
        print("check_python_pins: found no Python version pins at all", file=sys.stderr)
        return 1
    versions = {version for _, version in pins}
    if len(versions) == 1:
        return 0
    print("The Python version is pinned to different values:\n", file=sys.stderr)
    for location, version in pins:
        print(f"  {version:>5}  {location}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
