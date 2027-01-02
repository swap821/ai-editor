"""Bake the folds of the being's head from the operator's own painted brain.

    python tools/bake_folds.py frontend/public

It reads textures/brain/diffuse.png and normal.png and models/brain.glb, changes none of
them, and writes textures/being/folds.png (512 px): red is how high a place lies, green
how much light from above it catches. The dots of the being read it (cortexFolds.ts).

The height comes from the painted lines, blurred on the head itself and not in the flat
picture, so that no seam shows. The light comes from above and from outside at every
place, not from one side: the eye goes all the way round the head. About a minute.
"""

from __future__ import annotations

import json
import struct
import sys
import zlib
from collections.abc import Callable
from pathlib import Path

import numpy as np

SIZE = 512
ROUNDS, DOTS = 10, 500_000
#: The painted lines between these two widths are the folds (the head is about one wide).
FINE, BROAD = 0.0075, 0.03
GRID = 160
UP = np.array([0.0, 1.0, 0.0])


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


def write_png(path: Path, picture: np.ndarray) -> None:
    height, width, _ = picture.shape
    raw = b"".join(b"\x00" + picture[y].tobytes() for y in range(height))

    def part(name: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + name
            + data
            + struct.pack(">I", zlib.crc32(name + data))
        )

    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + part(b"IHDR", head)
        + part(b"IDAT", zlib.compress(raw, 9))
        + part(b"IEND", b"")
    )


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


def unit(vectors: np.ndarray) -> np.ndarray:
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


class Lines:
    """The painting's lines at a width, measured through the head's own space."""

    def __init__(self, places: np.ndarray, paint: np.ndarray) -> None:
        self.low = places.min(0) - 0.08
        self.cell = (np.ptp(places, axis=0).max() + 0.16) / GRID
        at = np.floor((places - self.low) / self.cell).astype(int)
        flat = at[:, 0] * GRID * GRID + at[:, 1] * GRID + at[:, 2]
        self.waves = [
            np.fft.rfftn(np.bincount(flat, value, GRID**3).reshape(GRID, GRID, GRID))
            for value in (paint - paint.mean(), np.ones(len(places)))
        ]
        f, half = np.fft.fftfreq(GRID) / self.cell, np.fft.rfftfreq(GRID) / self.cell
        self.squared = (
            f[:, None, None] ** 2 + f[None, :, None] ** 2 + half[None, None] ** 2
        )

    def at_width(self, width: float) -> Callable[[np.ndarray], np.ndarray]:
        kernel = np.exp(-2 * np.pi**2 * width * width * self.squared)
        value, weight = (
            np.fft.irfftn(wave * kernel, (GRID,) * 3, axes=(0, 1, 2))
            for wave in self.waves
        )
        field = value / np.maximum(weight, 1e-3 * weight.max())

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


def bake(public: Path) -> np.ndarray:
    places, uvs, normals, tangents, corners = read_model(public / "models/brain.glb")
    places = places * 0.01
    paint = read_png(public / "textures/brain/diffuse.png")[:, :, :3] @ np.array(
        [0.3, 0.59, 0.11]
    )
    bumps = (
        read_png(public / "textures/brain/normal.png")[:, :, :3].astype(float) / 127.5
        - 1
    )
    random = np.random.default_rng(3)
    a, b, c = (places[corners[:, i]] for i in range(3))
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1)

    def dots(count: int) -> Callable[[np.ndarray], np.ndarray]:
        which = random.choice(len(corners), count, p=area / area.sum())
        r1, r2 = np.sqrt(random.random(count)), random.random(count)
        weight = np.stack([1 - r1, r1 * (1 - r2), r1 * r2], 1)
        return lambda values: (values[corners[which]] * weight[:, :, None]).sum(1)

    def texel(uv: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        x, y = (np.clip((uv[:, i] * 1024).astype(int), 0, 1023) for i in (0, 1))
        return y, x

    many = dots(2_500_000)
    some = many(places)
    lines = Lines(some, paint[texel(many(uvs))])
    fine, broad = lines.at_width(FINE), lines.at_width(BROAD)
    spread = (fine(some[:300_000]) - broad(some[:300_000])).std()

    total, seen = np.zeros((SIZE * SIZE, 2)), np.zeros(SIZE * SIZE)
    for _ in range(ROUNDS):
        mix = dots(DOTS)
        place, uv, out = mix(places), mix(uvs), unit(mix(normals))
        mixed = mix(tangents)
        along = unit(mixed[:, :3] - out * (mixed[:, :3] * out).sum(1, keepdims=True))
        across = np.cross(out, along) * np.sign(mixed[:, 3:])
        y, x = texel(uv)
        bump = bumps[y, x]
        painted = (
            along * bump[:, :1] * 1.5
            + across * bump[:, 1:2] * 1.5
            + out * np.clip(bump[:, 2:3], 0.05, 1)
        )
        light = (unit(painted) * unit(0.75 * UP + out)).sum(1)
        t = np.clip(((fine(place) - broad(place)) / spread + 1.1) / 1.7, 0, 1)
        at = (y // 2) * SIZE + x // 2
        for channel, value in enumerate((t * t * (3 - 2 * t), np.clip(light, 0, 1))):
            total[:, channel] += np.bincount(at, value, SIZE * SIZE)
        seen += np.bincount(at, minlength=SIZE * SIZE)
    folds = np.where(seen[:, None] > 0, total / np.maximum(seen, 1)[:, None], np.nan)
    return beyond_the_seams(folds.reshape(SIZE, SIZE, 2))


def beyond_the_seams(folds: np.ndarray) -> np.ndarray:
    """A few texels further than the paint reaches, so that no dot reads an empty place."""
    for _ in range(6):
        empty = np.isnan(folds[:, :, 0])
        beside = np.stack([np.roll(folds, s, axis=a) for s in (1, -1) for a in (0, 1)])
        have = (~np.isnan(beside[:, :, :, :1])).sum(0)
        filled = np.nansum(beside, 0) / np.maximum(have, 1)
        folds = np.where(empty[:, :, None] & (have > 0), filled, folds)
    return np.nan_to_num(folds, nan=0.6)


def main() -> int:
    public = Path(sys.argv[1] if len(sys.argv) > 1 else "frontend/public")
    folds = bake(public)
    out = np.zeros((SIZE, SIZE, 3), np.uint8)
    out[:, :, :2] = np.clip(folds * 255, 0, 255).round()
    write_png(public / "textures/being/folds.png", out)
    for name, channel in (("height", 0), ("light", 1)):
        print(name, np.percentile(folds[:, :, channel], [5, 50, 95]).round(2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
