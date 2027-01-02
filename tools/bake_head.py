"""Bake the dots of the being's head from the operator's own painted brain.

    python tools/bake_head.py frontend/public

It reads textures/brain/diffuse.png and normal.png and models/brain.glb, changes none of
them, and writes textures/being/head.bin, which the page reads (headDots.ts).

Until 2 January 2027 chance placed 200,000 dots on a head 350 pixels wide: some lay in
heaps, others left gaps, and it looked like sand. Now every dot has its own place:

* threads: dots like pearls on lines that run round every painted furrow at even
  distances, as an engraver's lines follow a form;
* skin: between them dots at even distances, most of them on the ridges. The first ones
  alone are even too, so a weaker machine draws fewer and still no sand.

Everything is measured through the head's own space and not in the flat picture, so that
no seam shows. About half a minute.
"""

from __future__ import annotations

import json
import struct
import sys
import zlib
from collections.abc import Callable
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

Field = Callable[[np.ndarray], np.ndarray]

#: All lengths in the head's own size: it is about one wide.
#: The painted lines between these two widths are the folds.
FINE, BROAD = 0.0075, 0.03
GRID = 160
#: From the deepest furrow to the highest ridge; the height that stays where the model is.
DEPTH, LEVEL = 0.03, 0.62
#: From thread to thread, from pearl to pearl, and how far the first is from its furrow.
THREAD, PEARL, FIRST = 0.0125, 0.0038, 0.8
#: How softly a thread takes a corner.
SOFT = 0.0065
#: From dot to dot of the skin: the first ones, and when all are there.
SKIN = (0.0085, 0.0056)
#: How steep the folds look to the light, and the share of the painter's own fine relief.
STEEP, PAINTED = 0.026, 0.3
#: Where the head lies; a place is written in 65,535 steps of it.
LOW, WIDE = -0.5, 1.25


def read_png(path: Path) -> np.ndarray:
    data = path.read_bytes()
    width, height, _, kind = struct.unpack(">IIBB", data[16:26])
    at, packed = 8, b""
    while at < len(data):
        size = struct.unpack(">I", data[at : at + 4])[0]
        if data[at + 4 : at + 8] == b"IDAT":
            packed += data[at + 8 : at + 8 + size]
        at += 12 + size
    step = {2: 3, 6: 4, 0: 1}[kind]
    raw = np.frombuffer(zlib.decompress(packed), np.uint8).reshape(
        height, 1 + width * step
    )
    out = np.zeros((height, width * step), np.uint8)
    above = np.zeros(width * step, np.int32)
    for y in range(height):
        above = _unfiltered(raw[y, 0], raw[y, 1:].astype(np.int32), above, step)
        out[y] = above
    return out.reshape(height, width, step)


def _unfiltered(how: int, line: np.ndarray, above: np.ndarray, step: int) -> np.ndarray:
    if how == 0:
        return line
    if how == 2:
        return (line + above) & 255
    values, up, row = line.tolist(), above.tolist(), [0] * len(line)
    for x in range(len(row)):
        left, top = (row[x - step] if x >= step else 0), up[x]
        corner = up[x - step] if x >= step else 0
        if how == 1:
            guess = left
        elif how == 3:
            guess = (left + top) >> 1
        else:
            near = left + top - corner
            by_left, by_top, by_corner = (
                abs(near - left),
                abs(near - top),
                abs(near - corner),
            )
            if by_left <= by_top and by_left <= by_corner:
                guess = left
            else:
                guess = top if by_top <= by_corner else corner
        row[x] = (values[x] + guess) & 255
    return np.array(row, np.int32)


def read_model(path: Path) -> list[np.ndarray]:
    data = path.read_bytes()
    size = struct.unpack("<I", data[12:16])[0]
    about, body = json.loads(data[20 : 20 + size]), data[28 + size :]

    def read(index: int) -> np.ndarray:
        part = about["accessors"][index]
        view = about["bufferViews"][part["bufferView"]]
        start = view.get("byteOffset", 0) + part.get("byteOffset", 0)
        wide = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[part["type"]]
        kind = np.dtype({5126: "<f4", 5123: "<u2", 5125: "<u4"}[part["componentType"]])
        stride = view.get("byteStride")
        if stride and stride != wide * kind.itemsize:
            rows = [
                np.frombuffer(body, kind, wide, start + r * stride)
                for r in range(part["count"])
            ]
            return np.stack(rows)
        return np.frombuffer(body, kind, part["count"] * wide, start).reshape(
            part["count"], wide
        )

    piece = about["meshes"][0]["primitives"][0]
    names = ("POSITION", "TEXCOORD_0", "NORMAL", "TANGENT")
    return [read(piece["attributes"][name]).astype(float) for name in names] + [
        read(piece["indices"]).reshape(-1, 3)
    ]


def length(vectors: np.ndarray) -> np.ndarray:
    return np.linalg.norm(vectors, axis=1, keepdims=True)


def unit(vectors: np.ndarray) -> np.ndarray:
    return vectors / np.maximum(length(vectors), 1e-9)


def along_skin(vectors: np.ndarray, out: np.ndarray) -> np.ndarray:
    return vectors - out * (vectors * out).sum(1, keepdims=True)


class Blurred:
    """Values known at some places, as one smooth field through the head's own space."""

    def __init__(self, places: np.ndarray, values: np.ndarray) -> None:
        self.low, self.mean = places.min(0) - 0.08, values.mean()
        self.cell = (np.ptp(places, axis=0).max() + 0.16) / GRID
        at = np.floor((places - self.low) / self.cell).astype(int)
        flat = at[:, 0] * GRID * GRID + at[:, 1] * GRID + at[:, 2]
        self.waves = [
            np.fft.rfftn(np.bincount(flat, value, GRID**3).reshape(GRID, GRID, GRID))
            for value in (values - self.mean, np.ones(len(places)))
        ]
        f, half = np.fft.fftfreq(GRID) / self.cell, np.fft.rfftfreq(GRID) / self.cell
        self.squared = (
            f[:, None, None] ** 2 + f[None, :, None] ** 2 + half[None, None] ** 2
        )

    def at_width(self, width: float) -> Field:
        kernel = np.exp(-2 * np.pi**2 * width * width * self.squared)
        value, weight = (
            np.fft.irfftn(wave * kernel, (GRID,) * 3, axes=(0, 1, 2))
            for wave in self.waves
        )
        field = value / np.maximum(weight, 1e-3 * weight.max()) + self.mean

        def look(places: np.ndarray) -> np.ndarray:
            g = (places - self.low) / self.cell - 0.5
            corner = np.floor(g).astype(int)
            between, out = g - corner, np.zeros(len(places))
            for c in range(8):
                step = np.array([c >> 2 & 1, c >> 1 & 1, c & 1])
                share = np.prod(np.where(step, between, 1 - between), 1)
                j = np.clip(corner + step, 0, GRID - 1)
                out += share * field[j[:, 0], j[:, 1], j[:, 2]]
            return out

        return look


class Head:
    """The model with its paintings on."""

    def __init__(self, public: Path) -> None:
        places, self.uvs, self.normals, self.tangents, self.corners = read_model(
            public / "models/brain.glb"
        )
        self.places = places * 0.01
        self.random = np.random.default_rng(5)
        a, b, c = (self.places[self.corners[:, i]] for i in range(3))
        self.area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
        paint = read_png(public / "textures/brain/diffuse.png")[:, :, :3] @ np.array(
            [0.3, 0.59, 0.11]
        )
        bumps = read_png(public / "textures/brain/normal.png")[:, :, :3] / 127.5 - 1

        mix = self.anywhere(2_500_000)
        some, uv = mix(self.places), mix(self.uvs)
        x, y = (np.clip((uv[:, i] * 1024).astype(int), 0, 1023) for i in (0, 1))
        painted = Blurred(some, paint[y, x])
        fine, broad = painted.at_width(FINE), painted.at_width(BROAD)
        spread = (fine(some[:300_000]) - broad(some[:300_000])).std()
        self.raw: Field = lambda q: (fine(q) - broad(q)) / spread

        # A dense skin: every dot is brought back to the nearest place of it.
        few = slice(0, 900_000)
        self.skin, self.out = some[few], unit(mix(self.normals)[few])
        self.near = cKDTree(self.skin)
        mixed = mix(self.tangents)[few]
        along = unit(along_skin(mixed[:, :3], self.out))
        across = np.cross(self.out, along) * np.sign(mixed[:, 3:])
        bump = bumps[y[few], x[few]]
        self.painted = unit(
            along * bump[:, :1] * 1.5
            + across * bump[:, 1:2] * 1.5
            + self.out * np.clip(bump[:, 2:3], 0.05, 1)
        )

    def anywhere(self, count: int) -> Callable[[np.ndarray], np.ndarray]:
        """*count* places of the skin, every bit of it as likely as any other."""
        share = self.area / self.area.sum()
        which = self.random.choice(len(self.corners), count, p=share)
        r1, r2 = np.sqrt(self.random.random(count)), self.random.random(count)
        weight = np.stack([1 - r1, r1 * (1 - r2), r1 * r2], 1)
        return lambda values: (values[self.corners[which]] * weight[:, :, None]).sum(1)

    def height(self, places: np.ndarray) -> np.ndarray:
        t = np.clip((self.raw(places) + 1.1) / 1.7, 0, 1)
        return t * t * (3 - 2 * t)

    def onto(self, places: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        _, which = self.near.query(places, workers=-1)
        out = self.out[which]
        off = ((places - self.skin[which]) * out).sum(1, keepdims=True)
        return places - out * off, which


def uphill(field: Field, places: np.ndarray, out: np.ndarray) -> np.ndarray:
    """Where *field* grows along the skin, and how fast."""
    step = 0.004
    slope = [
        field(places + step * axis) - field(places - step * axis) for axis in np.eye(3)
    ]
    return along_skin(np.stack(slope, 1) / (2 * step), out)


def evenly(
    candidates: Callable[[], np.ndarray], apart: float, have: np.ndarray
) -> np.ndarray:
    """Add dots until no place is left: none nearer to another than *apart*."""
    poor = 0
    while poor < 4:
        new = candidates()
        thrown = len(new)
        if len(have):
            new = new[cKDTree(have).query(new, workers=-1)[0] > apart]
        gone = np.zeros(len(new), bool)
        for one, other in cKDTree(new).query_pairs(apart, output_type="ndarray"):
            if not gone[one]:
                gone[other] = True
        new = new[~gone]
        have = np.concatenate([have, new])
        poor = poor + 1 if len(new) < thrown * 0.004 else 0
    return have


def threads(head: Head) -> tuple[np.ndarray, Field]:
    """Pearls on lines round every furrow, and the field whose even steps the lines are."""
    furrow = head.skin[head.height(head.skin) < 0.10]
    away, _ = cKDTree(furrow).query(head.skin, workers=-1)
    from_furrow = Blurred(head.skin, away).at_width(SOFT)

    def lane(value: np.ndarray) -> np.ndarray:
        return np.maximum(np.round(value / THREAD - FIRST), 0) + FIRST

    def candidates() -> np.ndarray:
        q = head.anywhere(50_000)(head.places)
        q = q[head.height(q) > 0.04]
        for _ in range(4):
            _, which = head.near.query(q, workers=-1)
            slope = uphill(from_furrow, q, head.out[which])
            value = from_furrow(q)
            steep = np.maximum(length(slope), 0.25) ** 2
            step = (lane(value) * THREAD - value)[:, None] * slope / steep
            step *= np.minimum(1, THREAD / np.maximum(length(step), 1e-9))
            q, which = head.onto(q + step)
        value, slope = from_furrow(q), uphill(from_furrow, q, head.out[which])
        on_line = np.abs(value / THREAD - lane(value)) < 0.1
        return q[
            on_line & (value > THREAD * (FIRST - 0.15)) & (length(slope)[:, 0] > 0.3)
        ]

    return evenly(candidates, PEARL, np.empty((0, 3))), from_furrow


def skin(head: Head) -> np.ndarray:
    def candidates() -> np.ndarray:
        q = head.anywhere(50_000)(head.places)
        return q[head.random.random(len(q)) < 0.1 + 0.9 * head.height(q)]

    dots = np.empty((0, 3))
    for apart in SKIN:
        dots = evenly(candidates, apart, dots)
    return dots


def steps(places: np.ndarray) -> np.ndarray:
    """A number that changes slowly through the head: smooth, and without a pattern."""
    turn = np.array([[5.1, 2.3, -3.7], [-2.9, 4.6, 3.1], [3.4, -4.2, 5.3]])
    return np.sin(places @ turn.T * 2.1 + [0.4, 1.7, 2.9]).sum(1) / 6 + 0.5


def bake(public: Path) -> tuple[int, dict[str, np.ndarray]]:
    head = Head(public)
    pearls, from_furrow = threads(head)
    places, which = head.onto(np.concatenate([pearls, skin(head)]))
    out, height = head.out[which], head.height(places)
    lane = np.round(from_furrow(places) / THREAD - FIRST).astype(int)
    on_thread = np.arange(len(places)) < len(pearls)
    broad = unit(out - STEEP * uphill(head.raw, places, out))
    relief = unit(broad * (1 - PAINTED) + head.painted[which] * PAINTED)
    along = unit(np.cross(out, uphill(from_furrow, places, out)))
    lifted = places + out * ((height - LEVEL) * DEPTH)[:, None]

    def small(vectors: np.ndarray) -> np.ndarray:
        return np.clip(np.round(vectors * 127), -127, 127).astype(np.int8)

    def byte(values: np.ndarray) -> np.ndarray:
        return np.clip(np.round(values * 255), 0, 255).astype(np.uint8)

    return len(pearls), {
        "place": np.round((lifted - LOW) / WIDE * 65_535).astype("<u2"),
        "out": small(out),
        "relief": small(relief),
        "along": small(along),
        "height": byte(height),
        # 0 is skin; a thread says the how manieth from its furrow it is.
        "lane": np.where(on_thread, np.clip(lane + 1, 1, 255), 0).astype(np.uint8),
        # Where two colours meet, whole threads of both lie side by side.
        "weave": byte(np.mod(lane * 0.618034 + steps(places) * 1.2, 1)),
    }


def main() -> int:
    public = Path(sys.argv[1] if len(sys.argv) > 1 else "frontend/public")
    pearls, parts = bake(public)
    count = len(parts["height"])
    file = public / "textures/being/head.bin"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(
        struct.pack("<II", count, pearls)
        + b"".join(part.tobytes() for part in parts.values())
    )
    print(f"{count} dots, {pearls} of them on threads, {file.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
