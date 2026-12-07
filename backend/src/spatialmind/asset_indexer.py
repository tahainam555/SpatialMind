"""Index a local 3D-FUTURE download into a SpatialMind asset manifest (Agent 3).

3D-FUTURE ships ``model_info.json`` (one record per model with ``model_id``, ``category``,
``super-category``, ``style``, ``theme``, ``material``) and one folder per model containing
``raw_model.obj`` (real-world metres, Y-up), ``model.mtl``, ``texture.png`` and a preview
``image.jpg``. This tool:

1. maps 3D-FUTURE categories onto the SpatialMind catalog;
2. keeps a controlled, style-diverse subset (default five assets per category, proposal §6);
3. measures each mesh and rejects ones whose size is implausible for the category (wrong units,
   mislabelled or degenerate meshes);
4. copies only the chosen models next to the manifest, so the subset is small, portable and
   independent of the multi-gigabyte download (``--no-copy`` keeps absolute paths instead).

The source can be the extracted ``3D-FUTURE-model`` folder **or the downloaded zip itself**;
from a zip only the chosen models are extracted.

Usage::

    python -m spatialmind.asset_indexer --root D:/datasets/3D-FUTURE-model.zip
    # writes assets/manifest.json + assets/3d-future/<model_id>/...
    # then set ASSET_MANIFEST=assets/manifest.json (optionally ,assets/sample/manifest.json)

The dataset is licensed separately (research use, by application) and is never committed.
"""

from __future__ import annotations

import argparse
import io
import json
import shutil
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO, Any

from spatialmind.assets import REPO_ROOT, AssetManifest, AssetRecord
from spatialmind.catalog import CATALOG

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
    ("office chair", "chair"),  # "Lounge Chair / Cafe Chair / Office Chair"
    ("dining chair", "chair"),
    ("dressing chair", "chair"),
    ("sofa", "sofa"),  # footstools ("... / Sofastool / ...") are excluded below
    ("chair", "chair"),
    ("bed", "bed"),
    ("table lamp", "table_lamp"),
    ("filing cabinet", "filing_cabinet"),
)
EXCLUDED = ("kids bed", "bunk", "footstool", "barstool", "bed end stool")

MESH = "raw_model.obj"  # real-world scale; normalized_model.obj is unit-scaled, never used
COPIED = (MESH, "model.mtl", "texture.png", "image.jpg")
# Reject meshes more than this factor away from the catalog size on any axis.
MAX_DISTORTION = 2.5


def map_category(fine: str | None) -> str | None:
    key = (fine or "").lower()
    if any(word in key for word in EXCLUDED):
        return None  # adult furniture only; stools are not chairs for a desk
    return next((ours for needle, ours in CATEGORY_MAP if needle in key), None)


def _extents(lines: Iterable[str]) -> tuple[float, float, float] | None:
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    for line in lines:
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


def obj_extents(path: Path) -> tuple[float, float, float] | None:
    """(width, depth, height) of an OBJ mesh: x, z and y extents of a Y-up model."""
    with path.open(encoding="utf-8", errors="ignore") as fh:
        return _extents(fh)


def distortion(category: str, dims: tuple[float, float, float]) -> float:
    """Largest per-axis size ratio between a mesh and the catalog footprint (1.0 = exact)."""
    entry = CATALOG[category]
    ref = (entry.width, entry.depth, entry.height)
    return max(max(a / b, b / a) for a, b in zip(dims, ref, strict=True))


# -- dataset sources ------------------------------------------------------------------


class DatasetSource:
    """Read-only access to a 3D-FUTURE download (folder or zip)."""

    def model_info(self) -> list[dict[str, Any]]:  # pragma: no cover - interface
        raise NotImplementedError

    def open(self, model_id: str, name: str) -> IO[bytes] | None:  # pragma: no cover
        raise NotImplementedError

    def close(self) -> None:
        return None


class FolderSource(DatasetSource):
    def __init__(self, root: Path, model_info: Path | None = None) -> None:
        candidates = [model_info] if model_info else [
            root / "model_info.json",
            root / "3D-FUTURE-model" / "model_info.json",
        ]  # fmt: skip
        info = next((c for c in candidates if c and c.is_file()), None)
        if info is None:
            raise FileNotFoundError(f"model_info.json not found under {root}")
        self.info_path = info
        # model folders sit next to model_info.json unless --root points at them explicitly
        self.root = root if (root / "model_info.json").is_file() or model_info else info.parent

    def model_info(self) -> list[dict[str, Any]]:
        data: list[dict[str, Any]] = json.loads(self.info_path.read_text(encoding="utf-8"))
        return data

    def open(self, model_id: str, name: str) -> IO[bytes] | None:
        path = self.root / model_id / name
        return path.open("rb") if path.is_file() else None


class ZipSource(DatasetSource):
    def __init__(self, path: Path) -> None:
        self.zip = zipfile.ZipFile(path)
        infos = [n for n in self.zip.namelist() if n.endswith("model_info.json")]
        if not infos:
            self.zip.close()
            raise FileNotFoundError(f"model_info.json not found inside {path}")
        self.info_name = min(infos, key=len)
        self.prefix = str(PurePosixPath(self.info_name).parent)
        self.names = set(self.zip.namelist())

    def _member(self, model_id: str, name: str) -> str:
        parts = [p for p in (self.prefix, model_id, name) if p and p != "."]
        return "/".join(parts)

    def model_info(self) -> list[dict[str, Any]]:
        data: list[dict[str, Any]] = json.loads(self.zip.read(self.info_name))
        return data

    def open(self, model_id: str, name: str) -> IO[bytes] | None:
        member = self._member(model_id, name)
        return self.zip.open(member) if member in self.names else None

    def close(self) -> None:
        self.zip.close()


def open_source(root: Path, model_info: Path | None = None) -> DatasetSource:
    if root.is_file() and zipfile.is_zipfile(root):
        return ZipSource(root)
    return FolderSource(root, model_info)


# -- indexing -------------------------------------------------------------------------


@dataclass
class IndexReport:
    records: int = 0
    unmapped: int = 0
    missing_mesh: int = 0
    implausible: list[str] = field(default_factory=list)
    styles: dict[str, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))


def _measure(source: DatasetSource, model_id: str) -> tuple[float, float, float] | None:
    fh = source.open(model_id, MESH)
    if fh is None:
        return None
    with fh, io.TextIOWrapper(fh, encoding="utf-8", errors="ignore") as text:
        return _extents(text)


def _copy(source: DatasetSource, model_id: str, dest: Path) -> dict[str, str]:
    """Copy one model's files into ``dest``; returns the names that exist."""
    dest.mkdir(parents=True, exist_ok=True)
    out: dict[str, str] = {}
    for name in COPIED:
        fh = source.open(model_id, name)
        if fh is None:
            continue
        with fh, (dest / name).open("wb") as target:
            shutil.copyfileobj(fh, target)
        out[name] = name
    return out


def build_manifest(
    root: Path,
    model_info: Path | None = None,
    per_category: int = 5,
    *,
    copy_to: Path | None = None,
    manifest_dir: Path | None = None,
    source_name: str = "3d-future",
    report: IndexReport | None = None,
) -> AssetManifest:
    """Select, measure and (optionally) copy a style-diverse subset of the dataset.

    With ``copy_to``, model files are copied there and the manifest stores paths relative to
    ``manifest_dir`` (default: ``copy_to``'s parent); otherwise absolute paths into ``root``.
    """
    report = report if report is not None else IndexReport()
    source = open_source(root, model_info)
    try:
        return _build(source, per_category, copy_to, manifest_dir, source_name, report)
    finally:
        source.close()


def _build(
    source: DatasetSource,
    per_category: int,
    copy_to: Path | None,
    manifest_dir: Path | None,
    source_name: str,
    report: IndexReport,
) -> AssetManifest:
    records = source.model_info()
    report.records = len(records)
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in sorted(records, key=lambda r: str(r.get("model_id", ""))):
        ours = map_category(rec.get("category"))
        if ours and rec.get("model_id"):
            by_category[ours].append(rec)
        else:
            report.unmapped += 1

    base = (manifest_dir or (copy_to.parent if copy_to else Path.cwd())).resolve()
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
                model_id = str(rec["model_id"])
                dims = _measure(source, model_id)
                if dims is None:
                    report.missing_mesh += 1
                    continue
                if distortion(category, dims) > MAX_DISTORTION:
                    report.implausible.append(f"{model_id} ({category}, {dims})")
                    continue
                paths = _locate(source, model_id, copy_to, base)
                assets.append(
                    AssetRecord(
                        asset_id=f"{source_name}/{model_id}",
                        category=category,
                        source=source_name,
                        style=rec.get("style"),
                        theme=rec.get("theme"),
                        material=rec.get("material"),
                        width=dims[0],
                        depth=dims[1],
                        height=dims[2],
                        **paths,
                    )
                )
                report.styles[category][str(rec.get("style") or "unknown")] += 1
                chosen += 1
    return AssetManifest(version=2, source=source_name, assets=assets)


def _locate(
    source: DatasetSource, model_id: str, copy_to: Path | None, base: Path
) -> dict[str, str | None]:
    keys = {MESH: "model_path", "texture.png": "texture_path", "image.jpg": "thumbnail_path"}
    out: dict[str, str | None] = dict.fromkeys(keys.values())
    if copy_to is not None:
        folder = copy_to / model_id
        for name in _copy(source, model_id, folder):
            if name in keys:
                out[keys[name]] = (folder / name).resolve().relative_to(base).as_posix()
        return out
    assert isinstance(source, FolderSource), "a zip source needs copy_to"
    for name, key in keys.items():
        path = source.root / model_id / name
        if path.is_file():
            out[key] = str(path.resolve())
    return out


def summary(manifest: AssetManifest, report: IndexReport) -> str:
    lines = [
        f"Scanned {report.records} records; indexed {len(manifest.assets)} assets.",
        "",
        f"{'category':<14}{'assets':>7}  styles",
    ]
    counts = Counter(a.category for a in manifest.assets)
    for category in sorted(CATALOG):
        styles = ", ".join(f"{s} x{n}" for s, n in sorted(report.styles[category].items()))
        lines.append(f"{category:<14}{counts.get(category, 0):>7}  {styles or '-'}")
    lines.append("")
    lines.append(
        f"Skipped: {report.unmapped} outside the catalog, {report.missing_mesh} without "
        f"{MESH}, {len(report.implausible)} with an implausible size."
    )
    lines.extend(f"  implausible: {item}" for item in report.implausible[:10])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Index 3D-FUTURE into a SpatialMind manifest.")
    parser.add_argument(
        "--root", type=Path, required=True, help="3D-FUTURE-model folder or the downloaded .zip"
    )
    parser.add_argument("--model-info", type=Path, default=None, help="model_info.json path")
    parser.add_argument("--per-category", type=int, default=5)
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "assets" / "manifest.json")
    parser.add_argument(
        "--no-copy",
        action="store_true",
        help="reference the dataset in place (absolute paths) instead of copying the subset",
    )
    args = parser.parse_args(argv)
    if not args.root.exists():
        parser.error(f"{args.root} does not exist")
    out: Path = args.out
    copy_to = None if args.no_copy else out.parent / "3d-future"
    if copy_to is None and args.root.is_file():
        parser.error("--no-copy needs an extracted folder, not a zip")
    report = IndexReport()
    try:
        manifest = build_manifest(
            args.root,
            args.model_info,
            args.per_category,
            copy_to=copy_to,
            manifest_dir=out.parent,
            report=report,
        )
    except FileNotFoundError as exc:
        parser.error(str(exc))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    print(summary(manifest, report))
    print(f"\nWrote {out}")
    print(f"Use it with: ASSET_MANIFEST={out.as_posix()}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
