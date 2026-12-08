"""Headless Blender construction script for ``spatialmind.scene/v1`` payloads (Agent 3).

Usage (run by ``spatialmind.agents.blender_runner.BlenderRunner``)::

    blender -b --factory-startup --python-exit-code 1 -P build_scene.py -- scene.json out_dir

It builds the room shell (floor + walls with door/window cut-outs), imports each object's asset
(an OBJ mesh from the asset library, or a box primitive), scales it to the planned dimensions,
positions and rotates it, renders a top-down and a perspective view, saves ``scene.blend`` and
writes ``report.json`` with the world-space bounding box Blender measured for every object.
Those measurements let the backend check that the built scene matches the verified plan.

This file must stay self-contained: Blender's Python does not have ``spatialmind`` installed.
Everything above ``main`` is plain Python and is unit-tested without Blender.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

WALL_THICKNESS = 0.1
DOOR_HEIGHT = 2.1
WINDOW_SILL = 0.9
WINDOW_HEAD = 2.1

CATEGORY_COLORS: dict[str, tuple[float, float, float]] = {
    "bed": (0.42, 0.45, 0.85),
    "nightstand": (0.62, 0.42, 0.26),
    "desk": (0.30, 0.62, 0.48),
    "chair": (0.85, 0.62, 0.20),
    "wardrobe": (0.55, 0.40, 0.75),
    "dresser": (0.80, 0.42, 0.58),
    "bookshelf": (0.25, 0.60, 0.58),
    "sofa": (0.25, 0.58, 0.80),
    "armchair": (0.20, 0.50, 0.70),
    "coffee_table": (0.70, 0.50, 0.25),
    "tv_stand": (0.80, 0.33, 0.40),
    "filing_cabinet": (0.50, 0.55, 0.60),
    "table_lamp": (0.95, 0.85, 0.45),
}


# -- pure geometry (tested in CI) ------------------------------------------------------


def _wall_length(room: dict[str, Any], wall: str) -> float:
    return float(room["width"] if wall in ("north", "south") else room["depth"])


def wall_pieces(room: dict[str, Any]) -> list[dict[str, Any]]:
    """Solid wall boxes around the room, leaving holes for doors and windows.

    Each piece is ``{"name", "center": [x, y, z], "size": [sx, sy, sz]}`` in metres. Walls sit
    just outside the interior so the usable floor is exactly ``width x depth``. North/south
    walls are extended by the wall thickness at both ends to close the corners.
    """
    height = float(room["height"])
    t = WALL_THICKNESS
    pieces: list[dict[str, Any]] = []
    for wall in ("north", "south", "east", "west"):
        length = _wall_length(room, wall)
        ext = t if wall in ("north", "south") else 0.0
        holes = sorted(
            (
                float(op["offset"]) - float(op["width"]) / 2,
                float(op["offset"]) + float(op["width"]) / 2,
                op["kind"],
            )
            for op in room.get("openings", [])
            if op["wall"] == wall
        )
        # (along_lo, along_hi, z_lo, z_hi) spans in wall-local coordinates
        spans: list[tuple[float, float, float, float]] = []
        cursor = -ext
        for lo, hi, kind in holes:
            if lo > cursor:
                spans.append((cursor, lo, 0.0, height))
            if kind == "door":
                spans.append((lo, hi, DOOR_HEIGHT, height))
            else:
                spans.append((lo, hi, 0.0, WINDOW_SILL))
                spans.append((lo, hi, WINDOW_HEAD, height))
            cursor = max(cursor, hi)
        if length + ext > cursor:
            spans.append((cursor, length + ext, 0.0, height))

        for i, (lo, hi, z0, z1) in enumerate(spans):
            if hi - lo <= 1e-6 or z1 - z0 <= 1e-6:
                continue
            mid, size_along, zc, sz = (lo + hi) / 2, hi - lo, (z0 + z1) / 2, z1 - z0
            if wall == "north":
                center, size = [mid, room["depth"] + t / 2, zc], [size_along, t, sz]
            elif wall == "south":
                center, size = [mid, -t / 2, zc], [size_along, t, sz]
            elif wall == "east":
                center, size = [room["width"] + t / 2, mid, zc], [t, size_along, sz]
            else:
                center, size = [-t / 2, mid, zc], [t, size_along, sz]
            pieces.append({"name": f"wall_{wall}_{i}", "center": center, "size": size})
    return pieces


def camera_poses(room: dict[str, Any], aspect: float = 4 / 3) -> dict[str, dict[str, Any]]:
    """A top-down orthographic camera and a perspective camera looking over the south wall.

    ``aspect`` is the image width / height. Blender's ``ortho_scale`` spans the longer side of
    the image, so the scale must cover the room's depth stretched by the aspect ratio too,
    otherwise a landscape render crops the north and south ends of the room.
    """
    w, d, h = float(room["width"]), float(room["depth"]), float(room["height"])
    span = max(w, d * aspect) if aspect >= 1 else max(d, w / aspect)
    return {
        "topdown": {
            "location": [w / 2, d / 2, h + 6.0],
            "ortho_scale": span * 1.15,
            "type": "ORTHO",
        },
        "perspective": {
            "location": [w * 0.5 + w * 0.65, -d * 0.9, h + max(w, d) * 0.9],
            "target": [w / 2, d / 2, 0.4],
            "type": "PERSP",
            "lens": 28.0,
        },
    }


def parse_args(argv: list[str]) -> tuple[Path, Path]:
    args = argv[argv.index("--") + 1 :] if "--" in argv else []
    if len(args) != 2:
        raise SystemExit("usage: blender -b -P build_scene.py -- scene.json out_dir")
    return Path(args[0]), Path(args[1])


# -- Blender side (requires bpy) -------------------------------------------------------


def _material(bpy: Any, name: str, rgb: tuple[float, float, float]) -> Any:
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*rgb, 1.0)  # used by the Workbench engine
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    return mat


def _box(bpy: Any, name: str, center: list[float], size: list[float], mat: Any) -> Any:
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=center)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = size
    obj.data.materials.append(mat)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return obj


def _import_mesh(bpy: Any, path: str) -> Any | None:
    """Import an OBJ asset and join its parts into a single object."""
    before = set(bpy.data.objects)
    try:
        if hasattr(bpy.ops.wm, "obj_import"):  # Blender >= 3.2
            bpy.ops.wm.obj_import(filepath=path)
        else:  # pragma: no cover - legacy importer
            bpy.ops.import_scene.obj(filepath=path)
    except RuntimeError:
        return None
    parts = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    if not parts:
        return None
    bpy.ops.object.select_all(action="DESELECT")
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    if len(parts) > 1:
        bpy.ops.object.join()
    obj = bpy.context.active_object
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return obj


def _normalise_to_base(obj: Any) -> tuple[float, float, float]:
    """Move mesh data so the origin is at the bottom centre; return the mesh dimensions."""
    from mathutils import Matrix, Vector  # type: ignore[import-not-found]

    xs = [v[0] for v in obj.bound_box]
    ys = [v[1] for v in obj.bound_box]
    zs = [v[2] for v in obj.bound_box]
    offset = Vector(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, min(zs)))
    obj.data.transform(Matrix.Translation(-offset))
    return (max(xs) - min(xs) or 1.0, max(ys) - min(ys) or 1.0, max(zs) - min(zs) or 1.0)


def _place_object(bpy: Any, spec: dict[str, Any], mat: Any) -> Any:
    w, d, h = (float(v) for v in spec["dimensions"])
    obj = None
    model = spec.get("model_path")
    if model and Path(model).is_file():
        obj = _import_mesh(bpy, model)
    if obj is None:
        bpy.ops.mesh.primitive_cube_add(size=1.0)
        obj = bpy.context.active_object
    obj.name = spec["id"]
    mw, md, mh = _normalise_to_base(obj)
    obj.scale = (w / mw, d / md, h / mh)
    obj.location = spec["location"]
    obj.rotation_euler = (0.0, 0.0, math.radians(float(spec["rotation_z_deg"])))
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    return obj


def _camera(bpy: Any, name: str, pose: dict[str, Any]) -> Any:
    cam_data = bpy.data.cameras.new(name)
    cam_data.type = pose["type"]
    if pose["type"] == "ORTHO":
        cam_data.ortho_scale = pose["ortho_scale"]
    else:
        cam_data.lens = pose["lens"]
    cam = bpy.data.objects.new(name, cam_data)
    bpy.context.scene.collection.objects.link(cam)
    cam.location = pose["location"]
    if "target" in pose:
        target = bpy.data.objects.new(f"{name}_target", None)
        bpy.context.scene.collection.objects.link(target)
        target.location = pose["target"]
        track = cam.constraints.new(type="TRACK_TO")
        track.target = target
        track.track_axis = "TRACK_NEGATIVE_Z"
        track.up_axis = "UP_Y"
    return cam


def _world_bbox(obj: Any) -> dict[str, list[float]]:
    from mathutils import Vector

    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    return {
        "min": [round(min(c[i] for c in corners), 4) for i in range(3)],
        "max": [round(max(c[i] for c in corners), 4) for i in range(3)],
    }


def main(argv: list[str]) -> None:  # pragma: no cover - needs Blender
    import bpy  # type: ignore[import-not-found]

    scene_path, out_dir = parse_args(argv)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = json.loads(scene_path.read_text(encoding="utf-8"))
    room = payload["room"]

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    render_cfg = payload.get("render", {})
    scene.render.engine = render_cfg.get("engine", "BLENDER_WORKBENCH")
    if scene.render.engine == "BLENDER_WORKBENCH":
        scene.display.shading.light = "STUDIO"
        scene.display.shading.color_type = "MATERIAL"
        scene.display.shading.show_shadows = True
    res = render_cfg.get("resolution", [1280, 960])
    scene.render.resolution_x, scene.render.resolution_y = int(res[0]), int(res[1])

    floor_mat = _material(bpy, "floor", (0.78, 0.74, 0.68))
    wall_mat = _material(bpy, "wall", (0.92, 0.92, 0.90))
    _box(
        bpy,
        "floor",
        [room["width"] / 2, room["depth"] / 2, -0.01],
        [room["width"], room["depth"], 0.02],
        floor_mat,
    )
    for piece in wall_pieces(room):
        _box(bpy, piece["name"], piece["center"], piece["size"], wall_mat)

    measured: dict[str, dict[str, list[float]]] = {}
    for spec in payload["objects"]:
        rgb = CATEGORY_COLORS.get(spec["category"], (0.6, 0.6, 0.6))
        obj = _place_object(bpy, spec, _material(bpy, f"mat_{spec['id']}", rgb))
        bpy.context.view_layer.update()
        measured[spec["id"]] = _world_bbox(obj)

    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", type="SUN"))
    scene.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(40), 0.0, math.radians(30))

    renders: list[str] = []
    aspect = scene.render.resolution_x / scene.render.resolution_y
    for name, pose in camera_poses(room, aspect).items():
        scene.camera = _camera(bpy, name, pose)
        scene.render.filepath = str(out_dir / f"{name}.png")
        bpy.ops.render.render(write_still=True)
        renders.append(f"{name}.png")

    bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "scene.blend"))
    report = {
        "status": "ok",
        "blender_version": bpy.app.version_string,
        "renders": renders,
        "blend_file": "scene.blend",
        "objects": measured,
    }
    (out_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":  # pragma: no cover - needs Blender
    main(sys.argv)
