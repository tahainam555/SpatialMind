"""Scene Construction agent (Agent 3).

Builds the ``spatialmind.scene/v1`` payload from spatial memory: for every planned object it
retrieves a concrete asset (category + style + size, see ``spatialmind.assets``) and records the
exact transform and per-axis scale Blender must apply. The payload is consumed by
``spatialmind/blender/build_scene.py`` (run headless by ``BlenderRunner``), which imports,
scales, positions and rotates the assets, assembles the room and renders it. Blender only
executes the plan; it makes no placement decisions.

Blender convention: Z is up. Plan (x, y) maps to Blender (x, y); ``location`` is the centre of
the object's base footprint (z = its elevation, 0 on the floor); ``rotation_z_deg`` is CCW
rotation about Z; at rotation 0 the object's front faces -y.
"""

from __future__ import annotations

from typing import Any

from spatialmind.assets import AssetLibrary
from spatialmind.geometry.verifier import required_clearance
from spatialmind.memory import SpatialMemory

SCENE_FORMAT = "spatialmind.scene/v1"
_DEFAULT_LIBRARY = AssetLibrary()


def construct_scene(
    memory: SpatialMemory,
    style: str | None = None,
    library: AssetLibrary | None = None,
) -> dict[str, Any]:
    lib = library or _DEFAULT_LIBRARY
    room = memory.room
    objects: list[dict[str, Any]] = []
    for obj in memory.objects.values():
        match = lib.retrieve(obj.category, (obj.width, obj.depth, obj.height), style)
        objects.append(
            {
                "id": obj.id,
                "category": obj.category,
                "asset": match.asset.asset_id,
                "asset_source": match.asset.source,
                "model_path": match.asset.model_path,
                "texture_path": match.asset.texture_path,
                "thumbnail_path": match.asset.thumbnail_path,
                "scale": list(match.scale),
                "location": [obj.x, obj.y, obj.elevation],
                "rotation_z_deg": obj.rotation,
                "dimensions": [obj.width, obj.depth, obj.height],
                "supported_by": obj.supported_by,
                "front_clearance": required_clearance(memory, obj),
            }
        )
    return {
        "format": SCENE_FORMAT,
        "style": style,
        "room": {
            "width": room.width,
            "depth": room.depth,
            "height": room.height,
            "openings": [op.model_dump(mode="json") for op in room.openings],
        },
        "objects": objects,
    }
