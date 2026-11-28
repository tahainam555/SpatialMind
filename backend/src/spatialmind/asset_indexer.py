"""Index a local 3D-FUTURE download into a SpatialMind asset manifest (Agent 3).

3D-FUTURE ships ``model_info.json`` (one record per model with ``model_id``, ``category``,
``super-category``, ``style``, ``theme``, ``material``) and one folder per model containing
``raw_model.obj`` (real-world scale, Y-up) and ``texture.png``. This tool maps 3D-FUTURE
categories onto the SpatialMind catalog, measures each mesh's bounding box, and keeps a
controlled, style-diverse subset (default five assets per category, proposal §6).

Usage::

    python -m spatialmind.asset_indexer --root D:/3D-FUTURE-model --out assets/manifest.json
    # then: ASSET_MANIFEST=assets/manifest.json

The dataset itself is licensed separately and is never committed to this repository.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from spatialmind.assets import AssetManifest, AssetRecord

# Lower-case substring of the 3D-FUTURE fine category -> SpatialMind category (first match).
CATEGORY_MAP: tuple[tuple[str, str], ...] = (
    ("nightstand", "nightstand"),
    ("wardrobe", "wardrobe"),
    ("bookcase", "bookshelf"),
    ("shelf", "bookshelf"),
    ("tv stand", "tv_stand"),
    ("coffee table", "coffee_table"),
    ("drawer chest", "dresser"),
    ("dressing table", "dresser"),
    ("desk", "desk"),
    ("armchair", "armchair"),
    ("lounge chair", "armchair"),
    ("sofa", "sofa"),
    ("office chair", "chair"),
    ("dining chair", "chair"),
    ("chair", "chair"),
    ("stool", "chair"),
    ("bed", "bed"),
    ("table lamp", "table_lamp"),
)


def map_category(fine: str | None) -> str | None:
    key = (fine or "").lower()
    if "kids bed" in key or "bunk" in key:
        return None  # adult beds only; no filing-cabinet analogue in 3D-FUTURE
    return next((ours for needle, ours in CATEGORY_MAP if needle in key), None)


def obj_extents(path: Path) -> tuple[float, float, float] | None:
    """(width, depth, height) of an OBJ mesh: x, z and y extents of a Y-up model."""
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    with path.open(encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if not line.startswith("v "):
                continue
            parts = line.split()
            if len(parts) < 4:
                continue
            for i in range(3):
                v = float(parts[i + 1])
                lo[i] = min(lo[i], v)
                hi[i] = max(hi[i], v)
    if lo[0] == float("inf"):
        return None
    w, h, d = (hi[i] - lo[i] for i in range(3))
    if min(w, d, h) <= 1e-4:
        return None
    return round(w, 4), round(d, 4), round(h, 4)


def build_manifest(root: Path, model_info: Path, per_category: int = 5) -> AssetManifest:
    records: list[dict[str, Any]] = json.loads(model_info.read_text(encoding="utf-8"))
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in sorted(records, key=lambda r: str(r.get("model_id", ""))):
        ours = map_category(rec.get("category"))
        if ours:
            by_category[ours].append(rec)

    assets: list[AssetRecord] = []
    for category in sorted(by_category):
        # round-robin over styles so the subset is style-diverse
        by_style: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for rec in by_category[category]:
            by_style[str(rec.get("style") or "unknown")].append(rec)
        queues = [by_style[s] for s in sorted(by_style)]
        chosen = 0
        while chosen < per_category and any(queues):
            for queue in queues:
                if chosen >= per_category or not queue:
                    continue
                rec = queue.pop(0)
                folder = root / str(rec["model_id"])
                mesh = folder / "raw_model.obj"
                if not mesh.is_file():
                    mesh = folder / "normalized_model.obj"
                dims = obj_extents(mesh) if mesh.is_file() else None
                if dims is None:
                    continue
                texture = folder / "texture.png"
                assets.append(
                    AssetRecord(
                        asset_id=f"3d-future/{rec['model_id']}",
                        category=category,
                        source="3d-future",
                        style=rec.get("style"),
                        theme=rec.get("theme"),
                        material=rec.get("material"),
                        width=dims[0],
                        depth=dims[1],
                        height=dims[2],
                        model_path=str(mesh.resolve()),
                        texture_path=str(texture.resolve()) if texture.is_file() else None,
                    )
                )
                chosen += 1
    return AssetManifest(version=1, source="3D-FUTURE", assets=assets)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Index 3D-FUTURE into a SpatialMind manifest.")
    parser.add_argument("--root", type=Path, required=True, help="3D-FUTURE-model directory")
    parser.add_argument("--model-info", type=Path, default=None, help="model_info.json path")
    parser.add_argument("--per-category", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    info = args.model_info or args.root / "model_info.json"
    manifest = build_manifest(args.root, info, args.per_category)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    counts: dict[str, int] = defaultdict(int)
    for a in manifest.assets:
        counts[a.category] += 1
    print(f"indexed {len(manifest.assets)} assets: {dict(sorted(counts.items()))}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
