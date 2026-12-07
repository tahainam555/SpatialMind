"""Asset dataset pipeline: 3D-FUTURE indexing (folder or zip), the demo pack and asset serving."""

import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import spatialmind.sample_assets as sample_assets
from spatialmind.agents.construction import construct_scene
from spatialmind.agents.llm import MockProvider
from spatialmind.agents.planner import plan
from spatialmind.asset_indexer import (
    IndexReport,
    build_manifest,
    distortion,
    main,
    map_category,
)
from spatialmind.assets import AssetLibrary, load_library, resolve_manifest_path
from spatialmind.catalog import CATALOG
from spatialmind.controller.pipeline import Pipeline
from spatialmind.main import create_app, get_pipeline
from spatialmind.sample_assets import DESIGNS, Mesh, _normal, build_sample_pack
from spatialmind.schemas import ObjectRequest, SceneSpec


def obj(w: float, h: float, d: float) -> str:
    return f"mtllib model.mtl\nv 0 0 0\nv {w} {h} {d}\nf 1 2 1\n"


INFO = [
    {"model_id": "bed1", "category": "King-size Bed", "style": "Modern"},
    {"model_id": "bed2", "category": "Bed Frame", "style": "Classic"},
    {"model_id": "huge", "category": "Double Bed", "style": "Nordic"},  # authored in cm
    {"model_id": "stool", "category": "Footstool / Sofastool / Bed End Stool / Stool"},
    {"model_id": "desk1", "category": "Desk", "style": None},
]
MESHES = {
    "bed1": obj(1.8, 1.0, 2.1),
    "bed2": obj(1.6, 0.9, 2.0),
    "huge": obj(160, 90, 200),
    "desk1": obj(1.4, 0.76, 0.7),
}


def folder_dataset(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "model_info.json").write_text(json.dumps(INFO))
    for model_id, mesh in MESHES.items():
        (root / model_id).mkdir()
        (root / model_id / "raw_model.obj").write_text(mesh)
        (root / model_id / "model.mtl").write_text("newmtl m\nmap_Kd texture.png\n")
        (root / model_id / "image.jpg").write_bytes(b"jpg")
    (root / "bed1" / "texture.png").write_bytes(b"png")
    return root


def zip_dataset(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("3D-FUTURE-model/model_info.json", json.dumps(INFO))
        for model_id, mesh in MESHES.items():
            zf.writestr(f"3D-FUTURE-model/{model_id}/raw_model.obj", mesh)
            zf.writestr(f"3D-FUTURE-model/{model_id}/image.jpg", b"jpg")
    return path


# -- category mapping and plausibility ---------------------------------------------------


@pytest.mark.parametrize(
    ("fine", "ours"),
    [
        ("Lounge Chair / Cafe Chair / Office Chair", "chair"),
        ("Footstool / Sofastool / Bed End Stool / Stool", None),
        ("Barstool", None),
        ("Three-Seat / Multi-seat Sofa", "sofa"),
        ("Bookcase / jewelry Armoire", "bookshelf"),
        ("Filing Cabinet", "filing_cabinet"),
        ("Pendant Lamp", None),
    ],
)
def test_category_mapping(fine: str, ours: str | None) -> None:
    assert map_category(fine) == ours


def test_distortion() -> None:
    assert distortion("bed", (1.6, 2.0, 0.6)) == pytest.approx(1.0)
    assert distortion("bed", (160, 200, 60)) > 50


# -- indexing ----------------------------------------------------------------------------


def test_folder_index_copies_subset_with_relative_paths(tmp_path: Path) -> None:
    # model_info.json one level down (the extracted 3D-FUTURE-model folder) is found
    folder_dataset(tmp_path / "download" / "3D-FUTURE-model")
    report = IndexReport()
    out = tmp_path / "assets"
    manifest = build_manifest(
        tmp_path / "download", copy_to=out / "3d-future", manifest_dir=out, report=report
    )
    ids = {a.asset_id for a in manifest.assets}
    assert ids == {"3d-future/bed1", "3d-future/bed2", "3d-future/desk1"}
    assert report.unmapped == 1 and len(report.implausible) == 1 and "huge" in report.implausible[0]
    bed1 = next(a for a in manifest.assets if a.asset_id == "3d-future/bed1")
    assert bed1.model_path == "3d-future/bed1/raw_model.obj"
    assert bed1.texture_path == "3d-future/bed1/texture.png"
    assert bed1.thumbnail_path == "3d-future/bed1/image.jpg"
    assert (out / "3d-future" / "bed1" / "model.mtl").is_file()
    assert not (out / "3d-future" / "huge").exists()


def test_zip_index_extracts_only_chosen_models(tmp_path: Path) -> None:
    archive = zip_dataset(tmp_path / "3D-FUTURE-model.zip")
    out = tmp_path / "assets" / "manifest.json"
    assert main(["--root", str(archive), "--out", str(out), "--per-category", "1"]) == 0
    lib = load_library(str(out))
    assert lib.stats() == {"bed": 1, "desk": 1}
    bed = lib.by_category("bed")[-1]
    assert bed.model_path and Path(bed.model_path).is_file()  # resolved against the manifest
    assert sorted(p.name for p in (out.parent / "3d-future").iterdir()) == ["bed2", "desk1"]


def test_cli_errors(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(["--root", str(tmp_path / "missing")])
    with pytest.raises(SystemExit):  # no model_info.json
        main(["--root", str(tmp_path)])
    archive = zip_dataset(tmp_path / "d.zip")
    with pytest.raises(SystemExit):
        main(["--root", str(archive), "--no-copy"])
    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty, "w") as zf:
        zf.writestr("readme.txt", "x")
    with pytest.raises(SystemExit):
        main(["--root", str(empty), "--out", str(tmp_path / "m.json")])


def test_no_copy_keeps_absolute_paths(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = folder_dataset(tmp_path / "data")
    out = tmp_path / "m.json"
    assert main(["--root", str(root), "--out", str(out), "--no-copy"]) == 0
    assert "implausible: huge" in capsys.readouterr().out
    data = json.loads(out.read_text())
    assert all(Path(a["model_path"]).is_absolute() for a in data["assets"])


# -- library -----------------------------------------------------------------------------


def test_sources_rank_real_over_sample_over_procedural(tmp_path: Path) -> None:
    real = folder_dataset(tmp_path / "real")
    real_manifest = tmp_path / "real.json"
    main(["--root", str(real), "--out", str(real_manifest), "--no-copy"])
    sample = tmp_path / "sample" / "manifest.json"
    sample.parent.mkdir()
    sample.write_text(
        json.dumps(
            {
                "assets": [
                    {"asset_id": "sample/bed", "category": "bed", "source": "sample",
                     "width": 1.6, "depth": 2.0, "height": 0.6},
                    {"asset_id": "sample/lamp", "category": "table_lamp", "source": "sample",
                     "width": 0.3, "depth": 0.3, "height": 0.5, "model_path": "lamp.obj"},
                ]
            }
        )
    )  # fmt: skip
    lib = load_library(f"{real_manifest}, {sample}, {tmp_path / 'absent.json'}")
    assert lib.sources() == {"3d-future": 3, "sample": 2}
    assert lib.retrieve("bed", (1.6, 2.0, 0.6)).asset.source == "3d-future"
    lamp = lib.retrieve("table_lamp", (0.3, 0.3, 0.5)).asset
    assert lamp.source == "sample"
    assert lamp.model_path == str((sample.parent / "lamp.obj").resolve())
    assert lib.retrieve("wardrobe", (1.2, 0.6, 2.0)).asset.source == "procedural"
    assert lib.get("sample/lamp") is lamp and lib.get("nope") is None
    # duplicates across manifests are kept once
    assert len(AssetLibrary.from_manifest(sample, sample).external()) == 2


def test_manifest_paths_resolve_from_repo_root() -> None:
    assert resolve_manifest_path("backend/pyproject.toml") is not None
    assert resolve_manifest_path("definitely/not/here.json") is None


# -- demo pack ---------------------------------------------------------------------------


def extents(mesh: Mesh) -> tuple[float, float, float]:
    pts = [p for f in mesh.faces for p in f.points]
    span = [max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)]
    return span[0], span[2], span[1]  # width (x), depth (z), height (y)


@pytest.mark.parametrize("category", sorted(DESIGNS))
@pytest.mark.parametrize("classic", [False, True])
def test_demo_designs_match_catalog_and_face_outward(category: str, classic: bool) -> None:
    mesh = Mesh()
    DESIGNS[category][1](mesh, classic)
    entry = CATALOG[category]
    w, d, h = extents(mesh)
    assert w == pytest.approx(entry.width, abs=0.03)
    assert d == pytest.approx(entry.depth, abs=0.03)
    assert h == pytest.approx(entry.height, abs=0.03)
    assert map_category(DESIGNS[category][0]) == category


def test_mesh_faces_wind_outwards() -> None:
    mesh = Mesh()
    mesh.box(0, 1, 0, 2, 0, 3, 0)
    mesh.prism(0, 0, 1, 1, 0, 1, 0)
    for face in mesh.faces:
        centre = [sum(p[i] for p in face.points) / len(face.points) for i in range(3)]
        inner = (0.5, 1.0, 1.5) if face in mesh.faces[:6] else (0, 0.5, 0)
        outward = [c - o for c, o in zip(centre, inner, strict=True)]
        assert sum(a * b for a, b in zip(_normal(face.points), outward, strict=True)) > 0


def test_bed_front_faces_plus_z() -> None:
    """Front = +Z (3D-FUTURE convention): headboard and pillows, the tallest parts, are at -Z."""
    mesh = Mesh()
    DESIGNS["bed"][1](mesh, False)
    top = max(p[1] for f in mesh.faces for p in f.points)
    tall_z = [p[2] for f in mesh.faces for p in f.points if p[1] == pytest.approx(top)]
    assert max(tall_z) < 0


@pytest.fixture
def small_pack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    keep = {k: DESIGNS[k] for k in ("bed", "table_lamp")}
    monkeypatch.setattr(sample_assets, "DESIGNS", keep)
    out = tmp_path / "sample"
    assert sample_assets.main(["--out", str(out)]) == 0
    return out


def test_demo_pack_is_indexed_like_the_real_dataset(small_pack: Path) -> None:
    manifest = json.loads((small_pack / "manifest.json").read_text())
    assert manifest["source"] == "sample" and len(manifest["assets"]) == 4
    bed = next(a for a in manifest["assets"] if a["asset_id"] == "sample/bed-modern")
    assert bed["model_path"] == "models/bed-modern/raw_model.obj"
    folder = small_pack / "models" / "bed-modern"
    assert "map_Kd texture.png" in (folder / "model.mtl").read_text()
    assert Image.open(folder / "texture.png").size == (256, 128)
    assert Image.open(folder / "image.jpg").size == (256, 256)
    text = (folder / "raw_model.obj").read_text()
    assert text.count("\nf ") > 20 and "usemtl material_0" in text


def test_build_sample_pack_returns_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sample_assets, "DESIGNS", {"chair": DESIGNS["chair"]})
    manifest = build_sample_pack(tmp_path)
    assert [a.style for a in manifest.assets] == ["Classic", "Modern"]


def test_payload_uses_style_matched_demo_assets(small_pack: Path) -> None:
    lib = load_library(str(small_pack / "manifest.json"))
    spec = SceneSpec(
        style="classic",
        objects=[ObjectRequest(category="bed"), ObjectRequest(category="wardrobe")],
    )
    scene = construct_scene(plan(spec), spec.style, lib)
    by_cat = {o["category"]: o for o in scene["objects"]}
    assert by_cat["bed"]["asset"] == "sample/bed-classic"
    assert by_cat["bed"]["thumbnail_path"].endswith("image.jpg")
    assert by_cat["wardrobe"]["asset_source"] == "procedural"


# -- API ---------------------------------------------------------------------------------


def test_asset_endpoints(small_pack: Path) -> None:
    app = create_app(static_dir="")
    lib = load_library(str(small_pack / "manifest.json"))
    app.dependency_overrides[get_pipeline] = lambda: Pipeline(MockProvider(), lib)
    client = TestClient(app)

    listing = client.get("/api/assets").json()
    assert listing["sources"] == {"sample": 4}
    assert {a["asset_id"] for a in listing["assets"]} >= {"sample/bed-modern"}
    assert all(a["has_mesh"] and a["has_thumbnail"] for a in listing["assets"])

    model = client.get("/api/asset-files/model/sample/bed-modern")
    assert model.status_code == 200 and model.text.startswith("# SpatialMind demo asset")
    thumb = client.get("/api/asset-files/thumbnail/sample/bed-modern")
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
    assert client.get("/api/asset-files/texture/sample/bed-modern").status_code == 200

    for bad in (
        "/api/asset-files/model/procedural/bed",  # no mesh
        "/api/asset-files/model/sample/unknown",
        "/api/asset-files/manifest/sample/bed-modern",  # kind not allowed
        "/api/asset-files/model/..%2F..%2Fpyproject.toml",
    ):
        assert client.get(bad).status_code == 404, bad
