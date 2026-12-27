"""One of several equal parts of the backend's tests, for CI to run side by side.

    python scripts/suite_part.py 2/4 > part.txt
    python -m pytest @part.txt

In one line the suite took 47 minutes on Windows, and every merge waited for it. Every
fourth file into the same part spreads the slow ones well: 12.3, 9.8, 12.1 and 12.4
minutes, calculated from the run of 2026-12-27 with nothing to keep up to date.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def files_of(part: int, of: int, root: Path = REPO) -> list[str]:
    """The test files of *part* (from 1) of *of*; together the parts are all of them."""
    if not 1 <= part <= of:
        raise ValueError(f"there is no part {part} of {of}")
    every = sorted(
        path.relative_to(root).as_posix()
        for path in (root / "tests").rglob("*.py")
        if path.name.startswith("test_") or path.name.endswith("_test.py")
    )
    return every[part - 1 :: of]


if __name__ == "__main__":
    print("\n".join(files_of(*map(int, sys.argv[1].split("/")))))
