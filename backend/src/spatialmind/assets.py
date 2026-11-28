"""Asset library and retrieval for the Scene Construction agent (Agent 3).

The planner works with catalog footprints. Agent 3 maps every planned object to a concrete 3D
asset by *category + metadata filtering* (proposal §6): candidates of the right category are
ranked by style match and by how little they must be stretched to fit the planned dimensions.
Blender then scales the chosen mesh to exactly the planned size, so the verified layout is what
gets built.

Two sources are supported:

* ``procedural`` - one box primitive per catalog category (always available, used in CI);
* an external manifest, e.g. a controlled 3D-FUTURE subset indexed by
  ``scripts/index_3dfuture.py`` (``ASSET_MANIFEST=path/to/manifest.json``).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from pydantic import BaseModel, Field

from spatialmind.catalog import CATALOG

PROCEDURAL_PENALTY = 5.0  # any real mesh of the right category beats a primitive


class AssetRecord(BaseModel):
    asset_id: str
    category: str
    source: str = "procedural"
    style: str | None = None
    theme: str | None = None
    material: str | None = None
    width: float = Field(gt=0)
    depth: float = Field(gt=0)
    height: float = Field(gt=0)
    model_path: str | None = None
    texture_path: str | None = None


class AssetMatch(BaseModel):
    asset: AssetRecord
    scale: tuple[float, float, float]
    score: float


class AssetManifest(BaseModel):
    version: int = 1
    source: str = "custom"
    assets: list[AssetRecord] = Field(default_factory=list)


def _procedural() -> list[AssetRecord]:
    return [
        AssetRecord(
            asset_id=f"procedural/{e.category}",
            category=e.category,
            width=e.width,
            depth=e.depth,
            height=e.height,
        )
        for e in CATALOG.values()
    ]


def _matches(value: str | None, wanted: str | None) -> bool:
    return bool(value and wanted and wanted.lower() in value.lower())


class AssetLibrary:
    def __init__(self, assets: list[AssetRecord] | None = None) -> None:
        self.assets: list[AssetRecord] = _procedural() + list(assets or [])

    @classmethod
    def from_manifest(cls, path: str | Path) -> AssetLibrary:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        manifest = AssetManifest.model_validate(data)
        known = [a for a in manifest.assets if a.category in CATALOG]
        return cls(known)

    def by_category(self, category: str) -> list[AssetRecord]:
        return [a for a in self.assets if a.category == category]

    def stats(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for a in self.assets:
            if a.source != "procedural":
                out[a.category] = out.get(a.category, 0) + 1
        return out

    def rank(
        self,
        category: str,
        size: tuple[float, float, float],
        style: str | None = None,
    ) -> list[AssetMatch]:
        """Candidates for a planned object, best first (deterministic)."""
        out: list[AssetMatch] = []
        for asset in self.by_category(category):
            dims = (asset.width, asset.depth, asset.height)
            stretch = sum(abs(math.log(t / a)) for t, a in zip(size, dims, strict=True))
            score = -stretch
            if _matches(asset.style, style):
                score += 1.0
            if _matches(asset.theme, style):
                score += 0.5
            if asset.source == "procedural":
                score -= PROCEDURAL_PENALTY
            scale = tuple(round(t / a, 4) for t, a in zip(size, dims, strict=True))
            out.append(AssetMatch(asset=asset, scale=(scale[0], scale[1], scale[2]), score=score))
        out.sort(key=lambda m: (-m.score, m.asset.asset_id))
        return out

    def retrieve(
        self, category: str, size: tuple[float, float, float], style: str | None = None
    ) -> AssetMatch:
        ranked = self.rank(category, size, style)
        if not ranked:  # categories outside the catalog: fall back to a unit primitive
            asset = AssetRecord(
                asset_id=f"procedural/{category}", category=category, width=1, depth=1, height=1
            )
            return AssetMatch(asset=asset, scale=size, score=-PROCEDURAL_PENALTY)
        return ranked[0]


def load_library(manifest: str = "") -> AssetLibrary:
    """Library from a manifest path, or procedural-only when no manifest is configured."""
    if manifest and Path(manifest).is_file():
        return AssetLibrary.from_manifest(manifest)
    return AssetLibrary()
