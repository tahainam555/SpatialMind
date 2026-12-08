"""Iteration 2: asset retrieval, 3D-FUTURE indexing, Blender construction and rendering."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from spatialmind.agents.blender_runner import BlenderRunner, compare_construction, planned_bbox
from spatialmind.agents.construction import construct_scene
from spatialmind.agents.llm import MockProvider
from spatialmind.agents.planner import plan
from spatialmind.asset_indexer import build_manifest, main, map_category, obj_extents
from spatialmind.assets import AssetLibrary, AssetRecord, load_library
from spatialmind.blender.build_scene import camera_poses, parse_args, wall_pieces
from spatialmind.controller.pipeline import Pipeline, Stage
from spatialmind.schemas import ObjectRequest, SceneSpec

# -- asset retrieval ------------------------------------------------------------------


def real_bed(asset_id: str, style: str, width: float = 1.6) -> AssetRecord:
    return AssetRecord(
        asset_id=asset_id,
        category="bed",
        source="3d-future",
        style=style,
        width=width,
        depth=2.0,
        height=0.6,
        model_path="x.obj",
    )


def test_procedural_fallback_and_scaling() -> None:
    match = AssetLibrary().retrieve("bed", (1.6, 2.0, 0.6))
    assert match.asset.asset_id == "procedural/bed" and match.scale == (1.0, 1.0, 1.0)
    unknown = AssetLibrary().retrieve("piano", (1.5, 0.6, 1.2))
    assert unknown.asset.asset_id == "procedural/piano" and unknown.scale == (1.5, 0.6, 1.2)


def test_real_assets_win_and_style_breaks_ties() -> None:
    lib = AssetLibrary([real_bed("a", "Industrial"), real_bed("b", "Modern")])
    assert lib.retrieve("bed", (1.6, 2.0, 0.6), "modern").asset.asset_id == "b"
    assert lib.retrieve("bed", (1.6, 2.0, 0.6)).asset.asset_id == "a"  # deterministic tie-break
    sized = AssetLibrary([real_bed("narrow", "Modern", 1.0), real_bed("fit", "Modern", 1.6)])
    match = sized.retrieve("bed", (1.6, 2.0, 0.6))
    assert match.asset.asset_id == "fit"
    assert sized.retrieve("bed", (1.6, 2.0, 0.6)).scale == (1.0, 1.0, 1.0)
    assert sized.stats() == {"bed": 2}


def test_manifest_loading(tmp_path: Path) -> None:
    manifest = tmp_path / "m.json"
    manifest.write_text(
        json.dumps(
            {
                "assets": [
                    real_bed("a", "Modern").model_dump(),
                    {"asset_id": "z", "category": "spaceship", "width": 1, "depth": 1, "height": 1},
                ]
            }
        )
    )
    lib = load_library(str(manifest))
    assert lib.stats() == {"bed": 1}
    assert load_library(str(tmp_path / "missing.json")).stats() == {}


def test_construct_scene_records_assets_elevation_and_clearance() -> None:
    spec = SceneSpec(
        style="modern",
        objects=[ObjectRequest(category="desk"), ObjectRequest(category="table_lamp")],
    )
    scene = construct_scene(plan(spec), spec.style, AssetLibrary([real_bed("b", "Modern")]))
    by_id = {o["id"]: o for o in scene["objects"]}
    assert scene["style"] == "modern"
    assert by_id["table_lamp_1"]["location"][2] == pytest.approx(0.75)
    assert by_id["table_lamp_1"]["supported_by"] == "desk_1"
    assert by_id["desk_1"]["front_clearance"] == pytest.approx(0.7)


# -- 3D-FUTURE indexer ----------------------------------------------------------------


def write_obj(path: Path, w: float, h: float, d: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# mesh\nv 0 0 0\nv {w} {h} {d}\nvt 0 0\nf 1 2 1\n")


def fake_dataset(root: Path) -> Path:
    info = [
        {"model_id": "b1", "category": "King-size Bed", "style": "Modern"},
        {"model_id": "b2", "category": "Double Bed", "style": "Classic"},
        {"model_id": "b3", "category": "Double Bed", "style": "Modern"},
        {"model_id": "k1", "category": "Kids Bed", "style": "Modern"},
        {"model_id": "n1", "category": "Nightstand", "style": "Modern"},
        {"model_id": "x1", "category": "Pendant Lamp", "style": "Modern"},
        {"model_id": "m1", "category": "Wardrobe", "style": "Modern"},  # mesh missing
    ]
    write_obj(root / "b1" / "raw_model.obj", 1.8, 1.0, 2.1)
    write_obj(root / "b2" / "raw_model.obj", 1.6, 0.9, 2.0)
    write_obj(root / "b3" / "normalized_model.obj", 1.5, 0.8, 2.0)
    write_obj(root / "n1" / "raw_model.obj", 0.5, 0.6, 0.4)
    (root / "n1" / "texture.png").write_bytes(b"png")
    path = root / "model_info.json"
    path.write_text(json.dumps(info))
    return path


def test_indexer_builds_a_style_diverse_subset(tmp_path: Path) -> None:
    manifest = build_manifest(tmp_path, fake_dataset(tmp_path), per_category=2)
    beds = [a for a in manifest.assets if a.category == "bed"]
    assert len(beds) == 2 and {b.style for b in beds} == {"Modern", "Classic"}
    assert all(b.model_path and b.model_path.endswith("raw_model.obj") for b in beds)
    night = next(a for a in manifest.assets if a.category == "nightstand")
    assert (night.width, night.depth, night.height) == (0.5, 0.4, 0.6)
    assert night.texture_path and night.source == "3d-future"
    assert all(a.category != "wardrobe" for a in manifest.assets)


def test_indexer_helpers_and_cli(tmp_path: Path) -> None:
    assert map_category("Kids Bed") is None and map_category("Coffee Table") == "coffee_table"
    assert map_category(None) is None
    empty = tmp_path / "e.obj"
    empty.write_text("# nothing\n")
    assert obj_extents(empty) is None
    fake_dataset(tmp_path)
    out = tmp_path / "out" / "manifest.json"
    assert main(["--root", str(tmp_path), "--out", str(out)]) == 0
    # b3 only ships normalized_model.obj, which is unit-scaled and therefore never indexed
    assert load_library(str(out)).stats()["bed"] == 2


# -- Blender script helpers -------------------------------------------------------------


ROOM = {"width": 4.0, "depth": 3.0, "height": 2.7, "openings": []}


def area(pieces: list[dict[str, Any]], wall: str) -> float:
    total = 0.0
    for p in pieces:
        if p["name"].startswith(f"wall_{wall}_"):
            sx, sy, sz = p["size"]
            total += max(sx, sy) * sz
    return total


def test_wall_pieces_without_openings() -> None:
    pieces = wall_pieces(ROOM)
    assert len(pieces) == 4
    assert area(pieces, "north") == pytest.approx((4.0 + 0.2) * 2.7)
    assert area(pieces, "east") == pytest.approx(3.0 * 2.7)


def test_wall_pieces_cut_doors_and_windows() -> None:
    room = dict(
        ROOM,
        openings=[
            {"kind": "door", "wall": "south", "offset": 1.0, "width": 0.9},
            {"kind": "window", "wall": "north", "offset": 2.0, "width": 1.2},
        ],
    )
    pieces = wall_pieces(room)
    assert area(pieces, "south") == pytest.approx(4.2 * 2.7 - 0.9 * 2.1)
    assert area(pieces, "north") == pytest.approx(4.2 * 2.7 - 1.2 * (2.1 - 0.9))
    lintel = [p for p in pieces if p["name"].startswith("wall_south") and p["center"][2] > 2]
    assert lintel and lintel[0]["size"][0] == pytest.approx(0.9)


def test_cameras_and_args() -> None:
    cams = camera_poses(ROOM)
    assert cams["topdown"]["type"] == "ORTHO" and cams["perspective"]["type"] == "PERSP"
    assert parse_args(["blender", "--", "a.json", "out"]) == (Path("a.json"), Path("out"))
    with pytest.raises(SystemExit):
        parse_args(["blender"])


@pytest.mark.parametrize("aspect", [4 / 3, 1.0, 0.75])
def test_topdown_camera_fits_whole_room(aspect: float) -> None:
    """Regression: a 4:3 render of a square room used to crop its north and south ends."""
    room = {"width": 4.0, "depth": 4.0, "height": 2.6}
    scale = camera_poses(room, aspect)["topdown"]["ortho_scale"]
    # Blender's ortho_scale spans the longer image side; the other side is scaled by the aspect.
    view_w, view_d = (scale, scale / aspect) if aspect >= 1 else (scale * aspect, scale)
    assert view_w >= room["width"] and view_d >= room["depth"]


# -- Blender runner ------------------------------------------------------------------


def scene() -> dict[str, Any]:
    return construct_scene(plan(SceneSpec(objects=[ObjectRequest(category="bed")])))


def measured_for(s: dict[str, Any], shift: float = 0.0) -> dict[str, Any]:
    out = {}
    for o in s["objects"]:
        lo, hi = planned_bbox(o)
        out[o["id"]] = {"min": [lo[0] + shift, *lo[1:]], "max": [hi[0] + shift, *hi[1:]]}
    return out


class FakeBlender:
    def __init__(self, returncode: int = 0, shift: float = 0.0, exc: Exception | None = None):
        self.returncode, self.shift, self.exc = returncode, shift, exc
        self.cmd: list[str] = []

    def __call__(self, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.cmd = cmd
        if self.exc:
            raise self.exc
        payload = json.loads(Path(cmd[-2]).read_text())
        out = Path(cmd[-1])
        if self.returncode == 0:
            report = {
                "renders": ["topdown.png", "perspective.png"],
                "blend_file": "scene.blend",
                "blender_version": "4.2.0",
                "objects": measured_for(payload, self.shift),
            }
            (out / "report.json").write_text(json.dumps(report))
        return subprocess.CompletedProcess(cmd, self.returncode, "", "Error: boom\n")


def runner(tmp_path: Path, fake: FakeBlender) -> BlenderRunner:
    exe = tmp_path / "blender.exe"
    exe.write_text("")
    return BlenderRunner(str(exe), tmp_path / "renders", runner=fake)


def test_runner_skips_without_blender() -> None:
    assert BlenderRunner("").render(scene()).status == "skipped"
    assert not BlenderRunner("definitely-not-a-real-blender-binary").available


def test_runner_renders_and_checks_construction(tmp_path: Path) -> None:
    fake = FakeBlender()
    result = runner(tmp_path, fake).render(scene())
    assert result.status == "rendered" and not result.construction_issues
    assert result.renders == ["topdown.png", "perspective.png"]
    assert "-b" in fake.cmd and "--factory-startup" in fake.cmd
    assert (tmp_path / "renders" / str(result.run_id) / "scene.json").is_file()


def test_runner_flags_construction_drift(tmp_path: Path) -> None:
    result = runner(tmp_path, FakeBlender(shift=0.2)).render(scene())
    assert (
        result.status == "rendered" and "away from its planned box" in result.construction_issues[0]
    )


@pytest.mark.parametrize(
    ("fake", "message"),
    [
        (FakeBlender(returncode=1), "boom"),
        (FakeBlender(exc=subprocess.TimeoutExpired("blender", 1)), "timed out"),
        (FakeBlender(exc=OSError("denied")), "could not start"),
    ],
)
def test_runner_failures(tmp_path: Path, fake: FakeBlender, message: str) -> None:
    result = runner(tmp_path, fake).render(scene())
    assert result.status == "failed" and message in result.message


def test_compare_construction_missing_object_and_run_ids(tmp_path: Path) -> None:
    assert compare_construction(scene(), {}) == ["bed_1 was not built"]
    with pytest.raises(ValueError):
        BlenderRunner("x", tmp_path).output_dir("../etc")


def test_pipeline_render_stage(tmp_path: Path) -> None:
    pipeline = Pipeline(MockProvider(), blender=runner(tmp_path, FakeBlender()))
    result = pipeline.run("a bedroom with a bed and a wardrobe")
    assert result.render is not None and result.render.status == "rendered"
    render_step = next(s for s in result.trace if s.stage == Stage.RENDER)
    assert render_step.passed is True
