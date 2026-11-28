"""Test isolation: never read a developer's .env and never call real services.

Environment variables take precedence over ``.env`` in pydantic-settings, so pinning them here
keeps the suite offline and deterministic even when a local ``.env`` selects Gemini or Blender.
"""

from collections.abc import Iterator

import pytest

from spatialmind import main
from spatialmind.config import get_settings

OFFLINE = {
    "LLM_PROVIDER": "mock",
    "GEMINI_API_KEY": "",
    "BLENDER_PATH": "",
    "ASSET_MANIFEST": "",
}


def _clear_caches() -> None:
    for cached in (get_settings, main.get_pipeline, main.get_library, main.get_blender):
        clear = getattr(cached, "cache_clear", None)  # a test may have monkeypatched it
        if clear is not None:
            clear()


@pytest.fixture(autouse=True)
def offline_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for key, value in OFFLINE.items():
        monkeypatch.setenv(key, value)
    _clear_caches()
    yield
    _clear_caches()
