"""Manual live check of the real Gemini API through the full pipeline.

Not part of the automated test suite (CI never calls paid / rate-limited APIs). Run from
``backend/`` with a key in ``.env`` or the environment::

    .venv/Scripts/python.exe scripts/live_gemini_check.py

It exercises Agent 1 (text -> SceneSpec) and Agent 4's semantic verification (the rendered
plan is sent to the vision model).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from spatialmind.agents.llm import GeminiProvider
from spatialmind.controller.pipeline import Pipeline

PROMPTS = [
    "A modern bedroom with a double bed against the north wall, two nightstands beside the "
    "bed, a wardrobe opposite the bed, and a study desk near the window.",
    "A living room with a sofa facing the TV stand, a coffee table and an armchair.",
    "A small study with a desk, a chair, a bookshelf and a filing cabinet. Desk near the window.",
]


def load_env() -> None:
    """Read KEY=VALUE lines from the nearest .env without overriding the environment."""
    here = Path(__file__).resolve()
    for env_path in (here.parents[1] / ".env", here.parents[2] / ".env"):
        if env_path.is_file():
            for line in env_path.read_text(encoding="utf-8-sig").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.strip(), value.strip())
            return


def main() -> int:
    load_env()
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("ERROR: GEMINI_API_KEY is not set (use .env or the environment).")
        return 1
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    pipeline = Pipeline(GeminiProvider(api_key, model=model))

    for i, prompt in enumerate(PROMPTS, 1):
        print(f"--- Test {i}: {prompt[:70]}...")
        result = pipeline.run(prompt, max_iterations=2, semantic_check=True)
        print(f"  room_type  : {result.spec.room_type.value}")
        print(f"  objects    : {[f'{o.quantity}x {o.category}' for o in result.spec.objects]}")
        print(f"  relations  : {[c.describe() for c in result.spec.constraints]}")
        print(f"  passed     : {result.passed} after {result.iterations} refinement(s)")
        if result.semantic:
            s = result.semantic
            print(f"  semantic   : {s.verifier} {s.status} - {s.message} (agree {s.agreement:.0%})")
        print(f"  total_ms   : {result.total_ms:.0f}")
        print()
    print(f"All prompts ran against the real Gemini API ({model}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
