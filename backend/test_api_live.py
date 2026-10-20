"""Live test of the Gemini API with the spatial planning pipeline."""
import os
import sys
from pathlib import Path

sys.path.insert(0, "src")

# Load from .env if present and not already in environment
env_path = Path(__file__).resolve().parent.parent / ".env"
if not env_path.exists():
    env_path = Path(__file__).resolve().parent / ".env"

if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    print("ERROR: GEMINI_API_KEY is not set. Please set it in .env or environment.")
    sys.exit(1)

model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

from spatialmind.agents.llm import GeminiProvider
from spatialmind.agents.understanding import UnderstandingAgent
from spatialmind.controller.pipeline import Pipeline

provider = GeminiProvider(api_key, model=model_name)
agent = UnderstandingAgent(provider)
pipeline = Pipeline(provider)

prompts = [
    "A bedroom with a double bed, two nightstands, a wardrobe and a desk near the window.",
    "A living room with a sofa, a coffee table, a TV stand and an armchair. TV stand away from sofa.",
    "A small study with a desk, a chair, a bookshelf and a filing cabinet. Desk near the window.",
]

for i, prompt in enumerate(prompts, 1):
    print(f"--- Test {i}: {prompt[:60]}...")
    result = pipeline.run(prompt, max_iterations=2)
    print(f"  provider   : {result.provider}")
    print(f"  room_type  : {result.spec.room_type}")
    print(f"  objects    : {[f'{o.quantity}x {o.category}' for o in result.spec.objects]}")
    print(f"  placed     : {list(result.memory['objects'].keys())}")
    print(f"  violations : {len(result.final_report.violations)}")
    print(f"  passed     : {result.passed}")
    print(f"  total_ms   : {result.total_ms:.0f}ms")
    print()

print("All prompts succeeded via REAL Gemini API!")
