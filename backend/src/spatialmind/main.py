"""FastAPI application entrypoint."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from spatialmind import __version__
from spatialmind.agents.blender_runner import BlenderRunner
from spatialmind.agents.llm import ImageInput, MockProvider, build_provider, supports_vision
from spatialmind.agents.understanding import UnderstandingError
from spatialmind.assets import AssetLibrary, load_library
from spatialmind.catalog import CATALOG
from spatialmind.config import get_settings
from spatialmind.controller.pipeline import GenerationResult, Pipeline
from spatialmind.evaluation import BENCHMARK, EvaluationReport, evaluate

EXAMPLES = [
    "Create a bedroom with a bed, desk and wardrobe, with the desk near the window "
    "and enough space for movement.",
    "A bedroom with a double bed, two nightstands, a wardrobe and a desk with a chair. "
    "Keep the desk near the window and away from the bed.",
    "A living room with a sofa, a coffee table, a tv stand and an armchair.",
    "A small study with a desk, a chair, a bookshelf and a filing cabinet. Desk near the window.",
    "A modern bedroom with a double bed against the north wall, two nightstands beside the "
    "bed, a wardrobe opposite the bed, and a study desk near the window.",
    "A minimalist home office with a desk near the window, a chair facing the desk, a desk "
    "lamp on the desk and two bookshelves.",
]

ASSET_FILE_KINDS = {"model": "model_path", "texture": "texture_path", "thumbnail": "thumbnail_path"}
RENDER_FILES = frozenset({"topdown.png", "perspective.png", "scene.blend", "scene.json"})


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=2000)
    room_width: float | None = Field(default=None, ge=2.0, le=15.0)
    room_depth: float | None = Field(default=None, ge=2.0, le=15.0)
    max_iterations: int = Field(default=3, ge=0, le=6)
    inject_fault: bool = False
    semantic_check: bool = True
    # Optional reference photo as a data URL (data:image/png;base64,...), max 4 MB decoded.
    reference_image: str | None = Field(default=None, max_length=6_000_000)


class EvaluateRequest(BaseModel):
    # The offline mock keeps the benchmark fast and free; set true to use the configured LLM.
    use_configured_provider: bool = False


@lru_cache
def get_library() -> AssetLibrary:
    return load_library(get_settings().asset_manifest)


@lru_cache
def get_blender() -> BlenderRunner:
    s = get_settings()
    return BlenderRunner(s.blender_path, s.render_dir, s.blender_timeout_s)


@lru_cache
def get_pipeline() -> Pipeline:
    return Pipeline(build_provider(get_settings()), get_library(), get_blender())


def create_app(static_dir: str | None = None) -> FastAPI:
    app = FastAPI(title="SpatialMind API", version=__version__)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    @app.get("/api/health")
    def health() -> dict[str, object]:
        """Liveness probe used by CI, Docker and the hosting platform.

        Never fails because of configuration: capability probing errors are reported as
        ``degraded`` instead of turning the probe into a 500.
        """
        info: dict[str, object] = {
            "status": "ok",
            "version": __version__,
            "provider": get_settings().llm_provider,
        }
        factory = app.dependency_overrides.get(get_pipeline, get_pipeline)
        try:
            pipeline: Pipeline = factory()
        except Exception as exc:  # e.g. LLM_PROVIDER=gemini without GEMINI_API_KEY
            info["degraded"] = str(exc)
            return info
        info.update(
            provider=pipeline.provider.name,
            vision=supports_vision(pipeline.provider),
            blender=pipeline.blender is not None and pipeline.blender.available,
            assets=sum(pipeline.library.stats().values()),
        )
        return info

    @app.get("/api/catalog")
    def catalog() -> list[dict[str, object]]:
        return [
            {
                "category": e.category,
                "width": e.width,
                "depth": e.depth,
                "height": e.height,
                "freestanding": e.freestanding,
                "front_clearance": e.front_clearance,
                "supported_on": list(e.supported_on),
            }
            for e in CATALOG.values()
        ]

    @app.get("/api/assets")
    def assets(pipeline: Pipeline = Depends(get_pipeline)) -> dict[str, object]:
        lib = pipeline.library
        return {
            "external_by_category": lib.stats(),
            "sources": lib.sources(),
            "total": len(lib.assets),
            "assets": [
                {
                    "asset_id": a.asset_id,
                    "category": a.category,
                    "source": a.source,
                    "style": a.style,
                    "material": a.material,
                    "dimensions": [a.width, a.depth, a.height],
                    "has_mesh": a.has_mesh,
                    "has_thumbnail": bool(a.thumbnail_path),
                }
                for a in lib.external()
            ],
        }

    @app.get("/api/asset-files/{kind}/{asset_id:path}")
    def asset_file(
        kind: str, asset_id: str, pipeline: Pipeline = Depends(get_pipeline)
    ) -> FileResponse:
        """Mesh, texture or preview of a library asset (only paths listed in a manifest)."""
        asset = pipeline.library.get(asset_id)
        attr = ASSET_FILE_KINDS.get(kind)
        path = getattr(asset, attr, None) if asset is not None and attr else None
        if not path or not Path(path).is_file():
            raise HTTPException(status_code=404, detail="not found")
        return FileResponse(path, headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/api/examples")
    def examples() -> list[str]:
        return EXAMPLES

    @app.post("/api/generate")
    def generate(
        req: GenerateRequest, pipeline: Pipeline = Depends(get_pipeline)
    ) -> GenerationResult:
        image: ImageInput | None = None
        if req.reference_image:
            try:
                image = ImageInput.from_data_url(req.reference_image)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            return pipeline.run(
                req.prompt,
                room_width=req.room_width,
                room_depth=req.room_depth,
                max_iterations=req.max_iterations,
                with_fault=req.inject_fault,
                image=image,
                semantic_check=req.semantic_check,
            )
        except UnderstandingError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/benchmark")
    def benchmark() -> list[dict[str, object]]:
        return [
            {"id": c.id, "room_type": c.room_type, "prompt": c.prompt}
            for c in BENCHMARK
        ]  # fmt: skip

    @app.post("/api/evaluate")
    def run_evaluation(
        req: EvaluateRequest, pipeline: Pipeline = Depends(get_pipeline)
    ) -> EvaluationReport:
        if req.use_configured_provider:
            return evaluate(pipeline, BENCHMARK)
        return evaluate(Pipeline(MockProvider(), pipeline.library), BENCHMARK)

    @app.get("/api/renders/{run_id}/{name}")
    def render_file(
        run_id: str, name: str, pipeline: Pipeline = Depends(get_pipeline)
    ) -> FileResponse:
        if name not in RENDER_FILES or pipeline.blender is None:
            raise HTTPException(status_code=404, detail="not found")
        try:
            path = pipeline.blender.output_dir(run_id) / name
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="not found") from exc
        if not path.is_file():
            raise HTTPException(status_code=404, detail="not found")
        return FileResponse(path)

    if static_dir != "":
        candidates: list[Path] = []
        if static_dir:
            candidates.append(Path(static_dir))
        elif get_settings().static_dir:
            candidates.append(Path(get_settings().static_dir))
        else:
            candidates.append(Path(__file__).resolve().parents[3] / "frontend" / "dist")
            candidates.append(Path("/app/static"))
            candidates.append(Path("static"))

        for cand in candidates:
            if cand.is_dir() and (cand / "index.html").is_file():
                app.mount("/", StaticFiles(directory=str(cand), html=True), name="static")
                break
    return app


app = create_app()
