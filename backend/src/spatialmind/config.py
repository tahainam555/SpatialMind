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
    # Agent 3: optional asset manifest (built from 3D-FUTURE by scripts/index_3dfuture.py).
    asset_manifest: str = ""
    # Agent 3: path to the Blender executable; empty disables 3D construction/rendering.
    blender_path: str = ""
    blender_timeout_s: int = 300
    render_dir: str = "renders"


@lru_cache
def get_settings() -> Settings:
    return Settings()
