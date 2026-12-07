# SpatialMind

**Agentic Vision-Language Model with Spatial Memory for Indoor 3D Scene Generation**
*Final Year Project (Development Track) — v0.3.0, FYP-2 Iteration 2*

---

## 🎯 Architecture & Workflow

SpatialMind is a closed observe-and-improve loop rather than single-pass text-to-3D. Four agents
run under a deterministic state-machine controller (not a fifth "orchestrator" agent):

```
UNDERSTAND -> PLAN -> CONSTRUCT -> VERIFY ------------------> SEMANTIC_VERIFY -> RENDER -> DONE
                         ^           |  violations and budget left
                         +- REPLAN <-+  (spatial memory updated, rejected poses remembered)
```

| Agent | Responsibility | Module |
|---|---|---|
| **1 · Scene Understanding** | Text (+ optional reference photo) → validated `SceneSpec`: room type, style, objects, relations `NEAR`, `AWAY_FROM`, `BESIDE`, `OPPOSITE`, `FACING`, `ON`, `AGAINST_WALL`, `CLEARANCE`. Gemini (text + vision) or an offline deterministic mock. | `agents/understanding.py`, `agents/llm.py` |
| **2 · Spatial Planning + Memory** | Deterministic candidate generation (grid, wall-snapped, flush-contact and on-top-of-furniture poses), hard-constraint filtering, soft scoring (relations, facing, symmetry), multi-start, minimal-first repair. The LLM never outputs coordinates. | `agents/planner.py`, `memory.py` |
| **3 · Scene Construction** | Asset retrieval (category + style + size match, 3D-FUTURE subset or procedural fallback) → `spatialmind.scene/v1` payload → headless Blender build, render and `.blend` export, with Blender's measured geometry checked against the plan. | `agents/construction.py`, `assets.py`, `blender/build_scene.py`, `agents/blender_runner.py` |
| **4 · Verification + Refinement** | Geometric: 3D collisions, room bounds, support, door swing, window blocking, clearance, relation satisfaction; each violation carries severity + suggested fix. Semantic: the rendered plan is shown to the VLM, which judges each requested relation. | `geometry/verifier.py`, `agents/semantic.py`, `rendering/topdown.py` |

**Design decision.** Deterministic geometry is authoritative for pass/fail. The VLM verdict is
reported next to the geometric verdict for every relation, so a hallucinated "looks wrong"
cannot send the refinement loop into oscillation.

---

## 🚀 Running

### Quick start (single full-stack server)

```powershell
cd frontend; npm.cmd ci; npm.cmd run build; cd ..
cd backend
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m spatialmind.sample_assets   # demo furniture meshes (once)
.\.venv\Scripts\python.exe -m uvicorn spatialmind.main:app --port 8000
```

Open **http://localhost:8000**.

### Development mode (hot reload)

```powershell
# Terminal 1 - backend API
cd backend; .\.venv\Scripts\python.exe -m uvicorn spatialmind.main:app --reload --port 8000
# Terminal 2 - Vite dev server (proxies /api to :8000)
cd frontend; npm.cmd run dev
```

Open **http://localhost:5173**.

### Configuration (`.env`, see `.env.example`)

| Variable | Purpose |
|---|---|
| `LLM_PROVIDER` | `mock` (offline, default) or `gemini` |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini credentials / model (vision is used for reference photos and semantic verification) |
| `BLENDER_PATH` | Blender executable. Empty = skip the Blender build (the browser 3D preview still works) |
| `BLENDER_TIMEOUT_S`, `RENDER_DIR` | Blender run limit and output folder |
| `ASSET_MANIFEST` | Comma-separated asset manifests. The default finds an indexed 3D-FUTURE subset and the demo pack automatically; see [docs/ASSETS.md](docs/ASSETS.md) |

Keep keys in `.env` only; `.env` is git-ignored. The test suite pins itself to offline settings
(`tests/conftest.py`), so a local `.env` never makes tests call paid APIs.

### Furniture assets and Blender (Agent 3)

The 3D view shows real meshes from up to three sources, best first: an indexed **3D-FUTURE**
subset, the generated **demo pack**, and procedural boxes. 3D-FUTURE is licensed by application,
so you download it yourself; the indexer then reads the zip directly and copies a small
style-diverse subset into `assets/`. Full steps are in [docs/ASSETS.md](docs/ASSETS.md).

```powershell
cd backend
.\.venv\Scripts\python.exe -m spatialmind.sample_assets                                  # demo pack
.\.venv\Scripts\python.exe -m spatialmind.asset_indexer --root D:\3D-FUTURE-model.zip    # real data
$env:BLENDER_PATH="C:\Program Files\Blender Foundation\Blender 4.2\blender.exe"         # optional
```

With `BLENDER_PATH` set, each final scene is also built in Blender: assets are imported, scaled to the planned size, placed
and rotated, and walls are cut for doors and windows. Top-down and perspective renders are
shown in the **3D Scene** tab, `scene.blend` is saved under `RENDER_DIR/<run_id>/`, and
Blender's measured bounding boxes are compared with the verified plan.

### Evaluation (proposal §9)

```powershell
.\.venv\Scripts\python.exe -m spatialmind.evaluation --provider mock --markdown report.md --check
```

The command runs 10 prepared prompts (bedroom, living room, office) through five systems: a
no-memory single-pass **baseline**, a **single pass** with memory, the **full** loop, and a
fault-injected layout **without / with** the loop. It reports object completeness, relation
satisfaction, collision / boundary / clearance / door-window / support counts and refinement
effectiveness. The same suite is available in the UI's **Evaluation** tab. In CI it runs as a
regression gate and publishes its report.

Current result (mock understanding):

| System | Pass rate | Relations met | Collisions | Faults repaired |
|---|---|---|---|---|
| Baseline (no memory) | 0% | 42% | 57 | — |
| Full system | 100% | 100% | 0 | — |
| Fault, no loop | 0% | 88% | 11 | 0/10 |
| Fault + loop | 100% | 100% | 0 | 10/10 (1 iteration each) |

### Live Gemini check (manual, uses API quota)

```powershell
cd backend; .\.venv\Scripts\python.exe scripts\live_gemini_check.py
```

---

## 🖥️ Interface

A light, presentation-friendly layout with two pages, **Studio** and **Evaluation**.

1. **Compose.** Free text or one of the examples, a *Demonstrate self-repair* switch (fault injection), and options for refinement loops, room size, the semantic check and a **reference photo** (used only for room type, furniture and style cues).
2. **Result summary.** Verdict, score, objects placed, requirements met, violations before and after repair, refinement count and time, plus a five-step pipeline stepper (Understand → Plan → Construct → Verify → Refine).
3. **Layout & verification.** 2D plan with walls, door swing and keep-clear zones, windows, front arrows, items resting on furniture and a hover inspector. Beside it, the geometric checks, every requirement, remaining violations with severity and suggested fix, and the semantic (VLM) verdicts.
4. **3D scene.** An orbitable three.js preview of the exact payload Blender consumes, with the **retrieved furniture meshes** (or boxes), plus Blender renders when configured.
5. **Assets.** The asset chosen for each object, with thumbnail, source (3D-FUTURE, demo pack or procedural), size and scale.
6. **Trace & memory.** Every state-machine step with timing, and the spatial-memory event log.
7. **Data.** The contracts between agents (scene spec, spatial memory, construction payload) with copy.
8. **Evaluation.** Runs the benchmark: headline numbers, a visual system comparison and per-prompt tables.

---

## 🧪 CI/CD

- **Branches:** `main` (releases), `develop` (integration), `feature/*`.
- **CI** (`ci.yml`): Python 3.10–3.12 matrix with `ruff check`, `ruff format --check`, strict `mypy`, `pytest` (≥80% coverage enforced; currently ~95%), the evaluation regression gate and its report artifact. Frontend: `oxlint` and `tsc -b && vite build`. Plus a Docker build check.
- **CD** (`cd.yml`): Docker image to GHCR, tagged `latest`, `v<package version>` and the commit SHA, with a GitHub release `v<package version>`.

See [docs/ITERATION_2.md](docs/ITERATION_2.md) for this iteration's plan, what changed and what remains.
