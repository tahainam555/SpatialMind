"""Application settings, loaded from environment variables / a local .env file."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_provider: Literal["mock", "gemini"] = "mock"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    static_dir: str = ""
    # Agent 3: comma-separated asset manifests; missing files are skipped. The defaults pick up
    # an indexed 3D-FUTURE subset (python -m spatialmind.asset_indexer) and the demo pack
    # (python -m spatialmind.sample_assets) as soon as they exist; neither is committed.
    asset_manifest: str = "assets/manifest.json,assets/sample/manifest.json"
    # Agent 3: path to the Blender executable; empty disables 3D construction/rendering.
    blender_path: str = ""
    blender_timeout_s: int = 300
    render_dir: str = "renders"


@lru_cache
def get_settings() -> Settings:
    return Settings()
