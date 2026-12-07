"""Built-in demo asset pack: simple furniture meshes in the 3D-FUTURE folder layout.

3D-FUTURE is licensed by application and cannot ship with this repository. So that the mesh
path of Agent 3 (indexing, retrieval, the browser 3D view and Blender import) can be run and
demonstrated without it, this module generates a small, original, textured furniture set:
two styles (Modern, Classic) for every catalog category. Each model is written exactly as
3D-FUTURE lays it out (``<model_id>/raw_model.obj`` in metres, Y-up, front facing +Z,
``model.mtl``, ``texture.png``, preview ``image.jpg`` and a ``model_info.json``) and is then
indexed by :mod:`spatialmind.asset_indexer`, so it exercises the same code as the real data.

Usage::

    python -m spatialmind.sample_assets             # writes assets/sample/manifest.json
    # the default ASSET_MANIFEST already includes it; real 3D-FUTURE assets rank higher
"""

from __future__ import annotations

import argparse
import json
import math
import random
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from spatialmind.asset_indexer import IndexReport, build_manifest, summary
from spatialmind.assets import REPO_ROOT, AssetManifest

Vec = tuple[float, float, float]

# Swatches of the texture atlas (4 x 2 grid); every face samples exactly one swatch.
WOOD, WOOD_DARK, FABRIC, FABRIC_LIGHT, METAL, LIGHT, SHADE, DARK = range(8)
GRID = (4, 2)
SWATCH_PX = 64

PALETTES: dict[str, tuple[str, ...]] = {
    "Modern": (
        "#c9a57c",
        "#8c6a48",
        "#8e9aa8",
        "#ece8df",
        "#2f3540",
        "#f2f0ea",
        "#f6e7c8",
        "#1f2329",
    ),
    "Classic": (
        "#6e4428",
        "#3f2616",
        "#7b3030",
        "#dccaa8",
        "#b38f58",
        "#e7dcc6",
        "#f0e0bc",
        "#20150e",
    ),
}
GRAINY = {WOOD, WOOD_DARK}
TEXTURED = {FABRIC, FABRIC_LIGHT}


@dataclass(frozen=True)
class Face:
    points: tuple[Vec, ...]
    swatch: int


class Mesh:
    """A list of planar faces in model space (x right, y up, z towards the object's front)."""

    def __init__(self) -> None:
        self.faces: list[Face] = []

    def box(self, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float, s: int) -> None:
        c = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
        # corner index = 4*xi + 2*yi + zi; each quad is counter-clockwise seen from outside
        for quad in (
            (0, 1, 3, 2),
            (4, 6, 7, 5),
            (0, 4, 5, 1),
            (2, 3, 7, 6),
            (0, 2, 6, 4),
            (1, 5, 7, 3),
        ):
            self.faces.append(Face(tuple(c[i] for i in quad), s))

    def prism(
        self, cx: float, cz: float, r0: float, r1: float, y0: float, y1: float, s: int, n: int = 16
    ) -> None:
        """Truncated cone around the vertical axis (lamp bases, shades, round legs)."""
        ring = [(math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n)]
        lo = [(cx + r0 * a, y0, cz + r0 * b) for a, b in ring]
        hi = [(cx + r1 * a, y1, cz + r1 * b) for a, b in ring]
        for i in range(n):
            j = (i + 1) % n
            self.faces.append(Face((lo[i], hi[i], hi[j], lo[j]), s))
        self.faces.append(Face(tuple(reversed(hi)), s))  # top cap, facing +y
        self.faces.append(Face(tuple(lo), s))  # bottom cap, facing -y

    def legs(self, w: float, d: float, h: float, inset: float, t: float, s: int) -> None:
        for x in (-w / 2 + inset, w / 2 - inset - t):
            for z in (-d / 2 + inset, d / 2 - inset - t):
                self.box(x, x + t, 0, h, z, z + t, s)


# -- furniture designs (dimensions match the catalog footprints) ----------------------


def bed(m: Mesh, classic: bool) -> None:
    w, d = 1.6, 2.0
    m.box(-w / 2, w / 2, 0.08, 0.32, -d / 2, d / 2, WOOD)  # frame
    m.legs(w, d, 0.08, 0.03, 0.06, WOOD_DARK)
    m.box(-w / 2 + 0.04, w / 2 - 0.04, 0.32, 0.52, -d / 2 + 0.06, d / 2 - 0.03, LIGHT)  # mattress
    m.box(-w / 2 + 0.04, w / 2 - 0.04, 0.52, 0.55, -0.1, d / 2 - 0.03, FABRIC)  # throw
    for x in (-0.38, 0.38):  # pillows by the headboard
        m.box(x - 0.3, x + 0.3, 0.52, 0.6, -d / 2 + 0.1, -d / 2 + 0.5, FABRIC_LIGHT)
    top = 0.6 if classic else 0.58
    m.box(-w / 2, w / 2, 0.08, top, -d / 2, -d / 2 + 0.06, WOOD_DARK if classic else FABRIC)


def nightstand(m: Mesh, classic: bool) -> None:
    w, d, h = 0.45, 0.4, 0.55
    leg = 0.12 if not classic else 0.05
    m.box(-w / 2, w / 2, leg, h, -d / 2, d / 2, WOOD)
    m.legs(w, d, leg, 0.02, 0.03, WOOD_DARK)
    for y0 in (leg + 0.03, leg + (h - leg) / 2 + 0.01):
        m.box(
            -w / 2 + 0.03,
            w / 2 - 0.03,
            y0,
            y0 + (h - leg) / 2 - 0.05,
            d / 2,
            d / 2 + 0.01,
            WOOD_DARK if classic else LIGHT,
        )
        m.box(-0.05, 0.05, y0 + 0.08, y0 + 0.1, d / 2 + 0.01, d / 2 + 0.02, METAL)


def desk(m: Mesh, classic: bool) -> None:
    w, d, h = 1.2, 0.6, 0.75
    m.box(-w / 2, w / 2, h - 0.04, h, -d / 2, d / 2, WOOD)
    if classic:
        m.box(w / 2 - 0.42, w / 2 - 0.02, 0, h - 0.04, -d / 2 + 0.02, d / 2 - 0.02, WOOD_DARK)
        for y0 in (0.06, 0.28, 0.5):
            m.box(w / 2 - 0.4, w / 2 - 0.04, y0, y0 + 0.18, d / 2 - 0.02, d / 2 - 0.01, WOOD)
        m.box(-w / 2 + 0.02, -w / 2 + 0.07, 0, h - 0.04, -d / 2 + 0.02, d / 2 - 0.02, WOOD_DARK)
    else:
        m.legs(w, d, h - 0.04, 0.03, 0.04, METAL)
        m.box(-w / 2 + 0.06, w / 2 - 0.06, h - 0.2, h - 0.04, -d / 2 + 0.03, -d / 2 + 0.05, METAL)


def chair(m: Mesh, classic: bool) -> None:
    w, d, h = 0.5, 0.5, 0.9
    m.legs(w, d, 0.43, 0.03, 0.035, WOOD_DARK if classic else METAL)
    m.box(-w / 2, w / 2, 0.43, 0.48, -d / 2, d / 2, FABRIC)
    m.box(
        -w / 2 + 0.02, w / 2 - 0.02, 0.48, h, -d / 2, -d / 2 + 0.05, FABRIC if not classic else WOOD
    )


def wardrobe(m: Mesh, classic: bool) -> None:
    w, d, h = 1.2, 0.6, 2.0
    m.box(-w / 2, w / 2, 0.05, h, -d / 2, d / 2 - 0.02, WOOD)
    m.box(-w / 2 + 0.03, w / 2 - 0.03, 0, 0.05, -d / 2 + 0.03, d / 2 - 0.05, WOOD_DARK)
    for x0, x1 in ((-w / 2 + 0.02, -0.005), (0.005, w / 2 - 0.02)):
        m.box(x0, x1, 0.08, h - 0.03, d / 2 - 0.02, d / 2, WOOD_DARK if classic else LIGHT)
    for x in (-0.04, 0.025):
        m.box(x, x + 0.015, 0.9, 1.2, d / 2, d / 2 + 0.02, METAL)


def dresser(m: Mesh, classic: bool) -> None:
    w, d, h = 1.0, 0.5, 0.85
    m.box(-w / 2, w / 2, 0.08, h, -d / 2, d / 2 - 0.01, WOOD)
    m.legs(w, d, 0.08, 0.02, 0.04, WOOD_DARK)
    rows = 3
    step = (h - 0.12) / rows
    for i in range(rows):
        y0 = 0.1 + i * step
        m.box(
            -w / 2 + 0.03,
            w / 2 - 0.03,
            y0,
            y0 + step - 0.03,
            d / 2 - 0.01,
            d / 2,
            WOOD_DARK if classic else LIGHT,
        )
        m.box(-0.08, 0.08, y0 + step / 2 - 0.025, y0 + step / 2 - 0.005, d / 2, d / 2 + 0.02, METAL)


def bookshelf(m: Mesh, classic: bool) -> None:
    w, d, h = 0.8, 0.3, 1.8
    t = 0.025
    m.box(-w / 2, -w / 2 + t, 0, h, -d / 2, d / 2, WOOD)
    m.box(w / 2 - t, w / 2, 0, h, -d / 2, d / 2, WOOD)
    m.box(-w / 2 + t, w / 2 - t, 0, h, -d / 2, -d / 2 + 0.01, WOOD_DARK)
    rng = random.Random(7 if classic else 3)
    shelves = 5
    for i in range(shelves + 1):
        y = i * (h - t) / shelves
        m.box(-w / 2 + t, w / 2 - t, y, y + t, -d / 2, d / 2, WOOD)
        if i == shelves:
            break
        x = -w / 2 + t + 0.02
        while x < w / 2 - t - 0.08:  # books
            bw = rng.uniform(0.025, 0.05)
            bh = rng.uniform(0.18, 0.28)
            m.box(
                x,
                x + bw,
                y + t,
                y + t + bh,
                -d / 2 + 0.03,
                d / 2 - 0.04,
                rng.choice((FABRIC, FABRIC_LIGHT, DARK, WOOD_DARK)),
            )
            x += bw + 0.005


def sofa(m: Mesh, classic: bool, w: float = 2.0, d: float = 0.9) -> None:
    arm = 0.15
    m.legs(w, d, 0.1, 0.04, 0.05, WOOD_DARK if classic else METAL)
    m.box(-w / 2, w / 2, 0.1, 0.4, -d / 2, d / 2, FABRIC)  # base
    m.box(-w / 2 + arm, w / 2 - arm, 0.1, 0.85, -d / 2, -d / 2 + 0.2, FABRIC)  # back
    for x0 in (-w / 2, w / 2 - arm):  # arms
        m.box(x0, x0 + arm, 0.1, 0.62 if classic else 0.58, -d / 2, d / 2, FABRIC)
    seats = 3 if w > 1.5 else 1
    span = (w - 2 * arm) / seats
    for i in range(seats):
        x0 = -w / 2 + arm + i * span
        m.box(x0 + 0.01, x0 + span - 0.01, 0.4, 0.5, -d / 2 + 0.2, d / 2 - 0.02, FABRIC_LIGHT)
        m.box(x0 + 0.03, x0 + span - 0.03, 0.5, 0.8, -d / 2 + 0.2, -d / 2 + 0.32, FABRIC_LIGHT)


def armchair(m: Mesh, classic: bool) -> None:
    sofa(m, classic, 0.8, 0.8)


def coffee_table(m: Mesh, classic: bool) -> None:
    w, d, h = 1.0, 0.5, 0.45
    m.box(-w / 2, w / 2, h - 0.04, h, -d / 2, d / 2, WOOD)
    m.box(-w / 2 + 0.05, w / 2 - 0.05, 0.1, 0.13, -d / 2 + 0.05, d / 2 - 0.05, WOOD_DARK)
    m.legs(w, d, h - 0.04, 0.03, 0.04, WOOD_DARK if classic else METAL)


def tv_stand(m: Mesh, classic: bool) -> None:
    w, d, h = 1.2, 0.4, 0.5
    m.box(-w / 2, w / 2, 0.08, h, -d / 2, d / 2 - 0.01, WOOD)
    m.legs(w, d, 0.08, 0.03, 0.04, WOOD_DARK if classic else METAL)
    third = (w - 0.06) / 3
    for i in range(3):
        x0 = -w / 2 + 0.03 + i * third
        swatch = DARK if i == 1 else (WOOD_DARK if classic else LIGHT)
        m.box(x0 + 0.01, x0 + third - 0.01, 0.11, h - 0.03, d / 2 - 0.01, d / 2, swatch)


def filing_cabinet(m: Mesh, classic: bool) -> None:
    w, d, h = 0.45, 0.6, 0.7
    m.box(-w / 2, w / 2, 0, h, -d / 2, d / 2 - 0.01, WOOD_DARK if classic else LIGHT)
    for i in range(3):
        y0 = 0.03 + i * (h - 0.04) / 3
        m.box(
            -w / 2 + 0.02,
            w / 2 - 0.02,
            y0,
            y0 + (h - 0.04) / 3 - 0.02,
            d / 2 - 0.01,
            d / 2,
            WOOD if classic else LIGHT,
        )
        m.box(-0.07, 0.07, y0 + 0.14, y0 + 0.16, d / 2, d / 2 + 0.02, METAL)


def table_lamp(m: Mesh, classic: bool) -> None:
    m.prism(0, 0, 0.1, 0.09, 0, 0.03, METAL if classic else WOOD)
    m.prism(0, 0, 0.012, 0.012, 0.03, 0.3, METAL)
    m.prism(0, 0, 0.15, 0.1 if classic else 0.12, 0.28, 0.5, SHADE)


DESIGNS: dict[str, tuple[str, Callable[[Mesh, bool], None]]] = {
    # SpatialMind category -> (3D-FUTURE-style fine category, builder)
    "bed": ("King-size Bed", bed),
    "nightstand": ("Nightstand", nightstand),
    "desk": ("Desk", desk),
    "chair": ("Dining Chair", chair),
    "wardrobe": ("Wardrobe", wardrobe),
    "dresser": ("Drawer Chest / Corner cabinet", dresser),
    "bookshelf": ("Bookcase / jewelry Armoire", bookshelf),
    "sofa": ("Three-Seat / Multi-seat Sofa", sofa),
    "armchair": ("armchair", armchair),
    "coffee_table": ("Coffee Table", coffee_table),
    "tv_stand": ("TV Stand", tv_stand),
    "filing_cabinet": ("Filing Cabinet", filing_cabinet),
    "table_lamp": ("Table Lamp", table_lamp),
}


# -- writers --------------------------------------------------------------------------


def _hex(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def swatch_uv(swatch: int) -> tuple[float, float, float, float]:
    """(u0, v0, u1, v1) inside a swatch, inset so filtering never bleeds into a neighbour."""
    cols, rows = GRID
    col, row = swatch % cols, swatch // cols
    pad = 0.15
    u0, u1 = (col + pad) / cols, (col + 1 - pad) / cols
    v1, v0 = 1 - (row + pad) / rows, 1 - (row + 1 - pad) / rows  # OBJ v points up
    return u0, v0, u1, v1


def write_texture(path: Path, palette: tuple[str, ...], seed: int) -> None:
    cols, rows = GRID
    rng = random.Random(seed)
    img = Image.new("RGB", (cols * SWATCH_PX, rows * SWATCH_PX))
    px = img.load()
    assert px is not None
    for s, color in enumerate(palette):
        r, g, b = _hex(color)
        ox, oy = (s % cols) * SWATCH_PX, (s // cols) * SWATCH_PX
        for y in range(SWATCH_PX):
            band = math.sin(y * 0.55 + rng.random() * 0.3) * 9 if s in GRAINY else 0.0
            for x in range(SWATCH_PX):
                noise = rng.uniform(-6, 6) if s in TEXTURED else rng.uniform(-2, 2)
                k = band + noise
                px[ox + x, oy + y] = (_clamp(r + k), _clamp(g + k), _clamp(b + k))
    img.save(path, optimize=True)


def _clamp(v: float) -> int:
    return max(0, min(255, round(v)))


def write_obj(path: Path, mesh: Mesh) -> None:
    lines = ["# SpatialMind demo asset (metres, Y-up, front +Z)", "mtllib model.mtl", "o model"]
    verts: list[str] = []
    uvs: list[str] = []
    faces: list[str] = []
    for face in mesh.faces:
        u0, v0, u1, v1 = swatch_uv(face.swatch)
        corners = ((u0, v0), (u1, v0), (u1, v1), (u0, v1))
        idx = []
        for k, (x, y, z) in enumerate(face.points):
            verts.append(f"v {x:.4f} {y:.4f} {z:.4f}")
            u, v = corners[k % 4]
            uvs.append(f"vt {u:.4f} {v:.4f}")
            idx.append(len(verts))
        faces.append("f " + " ".join(f"{i}/{i}" for i in idx))
    lines += verts + uvs + ["usemtl material_0", "s off"] + faces
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_mtl(path: Path) -> None:
    path.write_text(
        "newmtl material_0\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\nd 1\nillum 1\nmap_Kd texture.png\n",
        encoding="utf-8",
    )


def write_thumbnail(path: Path, mesh: Mesh, palette: tuple[str, ...], size: int = 256) -> None:
    """Front-three-quarter preview (painter's algorithm), like 3D-FUTURE's image.jpg."""
    yaw, pitch = math.radians(-35), math.radians(22)
    light = (0.45, 0.8, 0.4)

    def view(p: Vec) -> Vec:
        x, y, z = p
        x, z = x * math.cos(yaw) + z * math.sin(yaw), -x * math.sin(yaw) + z * math.cos(yaw)
        y, z = y * math.cos(pitch) - z * math.sin(pitch), y * math.sin(pitch) + z * math.cos(pitch)
        return x, y, z

    polys: list[tuple[float, list[tuple[float, float]], tuple[int, int, int]]] = []
    for face in _subdivided(mesh.faces):
        pts = [view(p) for p in face.points]
        n = _normal(face.points)
        nv = _normal(tuple(pts))
        if nv[2] <= 1e-6:  # facing away from the camera (+z towards the viewer)
            continue
        shade = 0.55 + 0.45 * max(0.0, sum(a * b for a, b in zip(n, light, strict=True)))
        r, g, b = _hex(palette[face.swatch])
        depth = sum(p[2] for p in pts) / len(pts)
        rgb = (_clamp(r * shade), _clamp(g * shade), _clamp(b * shade))
        polys.append((depth, [(p[0], p[1]) for p in pts], rgb))
    xs = [x for _, flat, _ in polys for x, _ in flat]
    ys = [y for _, flat, _ in polys for _, y in flat]
    span = max(max(xs) - min(xs), max(ys) - min(ys)) or 1.0
    scale = size * 2 * 0.8 / span  # drawn at 2x and downsampled for anti-aliasing
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    img = Image.new("RGB", (size * 2, size * 2), (246, 247, 249))
    draw = ImageDraw.Draw(img)
    for _, flat, color in sorted(polys, key=lambda t: t[0]):
        xy = [(size + (x - cx) * scale, size - (y - cy) * scale) for x, y in flat]
        draw.polygon(xy, fill=color, outline=color)
    img.filter(ImageFilter.SMOOTH).resize((size, size), Image.Resampling.LANCZOS).save(
        path, quality=88
    )


def _subdivided(faces: list[Face], cell: float = 0.025) -> list[Face]:
    """Split quads into small cells so painter's-algorithm depth sorting is reliable."""
    out: list[Face] = []
    for face in faces:
        if len(face.points) != 4:
            out.append(face)
            continue
        a, b, _, d = face.points
        nu = max(1, math.ceil(math.dist(a, b) / cell))
        nv = max(1, math.ceil(math.dist(a, d) / cell))

        def at(i: float, j: float, a: Vec = a, b: Vec = b, d: Vec = d) -> Vec:
            return (
                a[0] + (b[0] - a[0]) * i + (d[0] - a[0]) * j,
                a[1] + (b[1] - a[1]) * i + (d[1] - a[1]) * j,
                a[2] + (b[2] - a[2]) * i + (d[2] - a[2]) * j,
            )

        for i in range(nu):
            for j in range(nv):
                u0, u1, v0, v1 = i / nu, (i + 1) / nu, j / nv, (j + 1) / nv
                out.append(Face((at(u0, v0), at(u1, v0), at(u1, v1), at(u0, v1)), face.swatch))
    return out


def _normal(points: tuple[Vec, ...]) -> Vec:
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = points[0], points[1], points[2]
    ux, uy, uz = bx - ax, by - ay, bz - az
    vx, vy, vz = cx - ax, cy - ay, cz - az
    n = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
    length = math.sqrt(sum(c * c for c in n)) or 1.0
    return n[0] / length, n[1] / length, n[2] / length


def write_dataset(root: Path) -> Path:
    """Write the demo set in 3D-FUTURE layout under ``root``; returns model_info.json."""
    info = []
    for c_index, (category, (fine, build)) in enumerate(sorted(DESIGNS.items())):
        for s_index, style in enumerate(PALETTES):
            model_id = f"{category.replace('_', '-')}-{style.lower()}"
            mesh = Mesh()
            build(mesh, style == "Classic")
            folder = root / model_id
            folder.mkdir(parents=True, exist_ok=True)
            write_obj(folder / "raw_model.obj", mesh)
            write_mtl(folder / "model.mtl")
            write_texture(folder / "texture.png", PALETTES[style], c_index * 10 + s_index)
            write_thumbnail(folder / "image.jpg", mesh, PALETTES[style])
            info.append(
                {
                    "model_id": model_id,
                    "category": fine,
                    "super-category": "Demo",
                    "style": style,
                    "theme": None,
                    "material": "Wood" if category not in {"sofa", "armchair"} else "Cloth",
                }
            )
    path = root / "model_info.json"
    path.write_text(json.dumps(info, indent=2), encoding="utf-8")
    return path


def build_sample_pack(out_dir: Path, report: IndexReport | None = None) -> AssetManifest:
    """Generate, index and copy the demo pack into ``out_dir`` (manifest.json + models/)."""
    with tempfile.TemporaryDirectory() as tmp:
        write_dataset(Path(tmp))
        manifest = build_manifest(
            Path(tmp),
            per_category=len(PALETTES),
            copy_to=out_dir / "models",
            manifest_dir=out_dir,
            source_name="sample",
            report=report,
        )
    (out_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the SpatialMind demo asset pack.")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "assets" / "sample")
    args = parser.parse_args(argv)
    report = IndexReport()
    manifest = build_sample_pack(args.out, report)
    print(summary(manifest, report))
    print(f"\nWrote {args.out / 'manifest.json'}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
