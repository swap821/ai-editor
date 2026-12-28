"""``python -m tools.face_look``: see the package."""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from tools.face_look import being, card, reaction, robot, states


LOOKS = ("robot", "states", "being", "reaction", "card")


def _size(text: str) -> tuple[int, int]:
    width, height = (int(part) for part in text.split("x"))
    return width, height


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.face_look")
    parser.add_argument("look", choices=LOOKS)
    parser.add_argument("face", type=Path, help="the folder of a built face")
    parser.add_argument(
        "--out", type=Path, default=Path(tempfile.gettempdir()) / "gagos-face-look"
    )
    parser.add_argument(
        "--only",
        default="",
        help="robot: " + ",".join(robot.PARTS) + "; states: names from states.STATES",
    )
    parser.add_argument("--sizes", default="", help="states: like 1536x730,1024x600")
    asked = parser.parse_args(argv)
    only = tuple(filter(None, asked.only.split(",")))
    known = {"robot": robot.PARTS, "states": states.STATES}.get(asked.look, ())
    if unknown := [name for name in only if name not in known]:
        parser.error(f"unknown: {', '.join(unknown)}")
    if asked.look == "robot":
        robot.run(asked.face, asked.out, only or robot.PARTS)
    elif asked.look == "states":
        sizes = tuple(map(_size, filter(None, asked.sizes.split(","))))
        states.run(asked.face, asked.out, only, sizes or states.SIZES)
    elif asked.look == "being":
        being.run(asked.face, asked.out)
    else:
        {"reaction": reaction, "card": card}[asked.look].run(asked.face)
        return 0
    print(f"pictures in {asked.out}")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", line_buffering=True)
    raise SystemExit(main())
