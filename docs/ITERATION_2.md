# Iteration 2 (v0.2.0): closing the gap to the proposal

FYP-1 delivered a working loop: understanding, planning with spatial memory, a construction
*contract*, geometric verification and a refinement loop. This iteration implements the remaining
proposal requirements that can be built and verified without external assets. It also fixes
defects found while auditing the v0.1.0 code.

## Goals, mapped to the proposal

| # | Proposal requirement | Status in v0.1.0 | Delivered in v0.2.0 |
|---|---|---|---|
| 1 | §2 Relations such as "beside", "opposite", "near" | Only `NEAR`, `AWAY_FROM`, `AGAINST_WALL`, `CLEARANCE`; "beside" was parsed as `NEAR` | New `BESIDE`, `OPPOSITE`, `FACING`, `ON` relations, used by Agent 1 (prompt + mock), the planner's scoring and the verifier |
| 2 | §7 Support checks ("objects that should rest on other objects actually do") | Not implemented | `table_lamp` category with `supported_on`; poses with `elevation`/`supported_by`; 3D (height-aware) collisions; support verifier; dependents move with their supporter during repair |
| 3 | §7 Structured feedback: violation, affected object, **severity**, **suggested action** | Kind + objects + message | Each violation carries `severity` (critical / major / minor) and `suggestion` |
| 4 | §6 Asset retrieval by category and metadata | `placeholder/<category>` stub | `AssetLibrary` ranks by category, style match and size distortion, with per-axis scale factors; procedural fallback; 3D-FUTURE indexer (`python -m spatialmind.asset_indexer`) builds a style-diverse subset of 5 per category |
| 5 | §6 Blender import, scale, position, rotate, render | Payload only | `blender/build_scene.py` (headless `bpy`): room shell with door/window cut-outs, OBJ import and normalisation, Workbench renders (top-down + perspective), `.blend` export, measured bounding boxes; `BlenderRunner` runs it and checks the built geometry against the plan |
| 6 | §7 Semantic verification: rendered scene → VLM judges each relation | Not implemented | `SemanticVerifier`: labelled top-down PNG + relation statements to Gemini vision; per-relation verdict, confidence, reason and agreement with geometry; offline geometric oracle when no vision model is configured |
| 7 | §2 Optional reference image (semantic/style cues only) | Not implemented | `reference_image` on the API and UI; passed to Gemini as an image part; reported as `used` / `ignored` |
| 8 | §9 Evaluation: completeness, relation satisfaction, collision / boundary / clearance counts, refinement effectiveness, single-pass baseline without memory/verification/refinement | Only a `max_iterations=0` toggle | `spatialmind.evaluation`: 10-prompt suite across all room types and 5 systems; CLI, API, UI tab, CI regression gate and report artifact |
| 9 | §5 Soft preferences (symmetry, balance) | Not implemented | Symmetry score; flush-contact candidates; anchor companions placed right after their anchor |

## Defects fixed

- **CI was red on `develop`.** `ruff check` (5 errors) and `ruff format --check` (2 files) failed; the cause was the long line in `llm.py` and the live-test script in the backend root. The script is now `backend/scripts/live_gemini_check.py` and passes lint.
- **Secret hygiene.** A live Gemini key had been written into `.env.example` (uncommitted; not in git history). The file is restored, and keys live only in the git-ignored `.env`. Rotating that key is still recommended.
- **Tests read the developer's `.env`.** With `LLM_PROVIDER=gemini` locally, tests could call the real API. `tests/conftest.py` now pins offline settings.
- **Fault repair cascaded.** Replan lifted *every* object named in a violation, so the injected fault in the proposal example evicted the bed and failed after 3 iterations. Replan now does a minimal repair first (lift only the lowest-priority object per violation) and escalates to a full repair afterwards. All 10 injected faults are now repaired in 1 iteration.
- **Fault injection could be a no-op.** For example, it "moved" a lamp onto the spot it already occupied. It now moves a floor object to a distinct pose, and items resting on that object move with it.
- **Room-type misparse.** "A bedroom with a study desk" was classified as an office.
- **Parser gaps.** "bookshelves" was dropped; "a lamp on each nightstand" produced one lamp.
- **Layout quality.** Grid quantisation left nightstands 0.15 m from the bed, so both ended up on one side. This is fixed by the contact candidates, symmetry and companion ordering above, and by tightening `BESIDE` to "alongside and adjacent".
- **UI.** Door swing arcs drew a 60° chord (missing entirely on east/west walls). The clearance preview was a hardcoded 0.6 m. Wall labels claimed "Window Wall" / "Entrance" regardless of the room. FastAPI validation errors showed as `[object Object]`.
- **CD.** The release tag was hardcoded to `v0.1.0-mid-eval`; it now derives from the package version.
- **Health probe.** It no longer depends on a valid LLM configuration; it reports `degraded` instead.
- **Dependencies.** Vite 8.3.0 dev-server advisories were fixed (patch update to 8.4.0); `npm audit` is clean.

## Verification

- Backend: 135 tests pass; ruff and format clean; mypy strict clean; coverage ~95%.
- Frontend: `oxlint` clean; `tsc -b && vite build` clean. three.js is lazy-loaded, so the initial bundle is ~255 kB.
- End-to-end smoke test against the running full-stack server: UI and lazy chunk served; generate with fault injection → refined in 1 iteration with all stages traced; evaluation endpoint matches the CLI.
- Rendered plans were inspected visually; this is how the label-overlap and nightstand-placement issues were found.

## What remains (needs resources outside this repository)

1. **Run the Blender path for real.** Blender is not installed on the development machine. The script is written for Blender ≥ 3.2 (`wm.obj_import`, Workbench engine), and its pure-Python parts (walls, cameras, arguments) and the runner/construction check are unit-tested with a fake Blender. The first real run may need small API adjustments.
2. **Download and index the 3D-FUTURE subset.** The dataset licence requires manual download. Verify the front-facing convention of the imported meshes; the script assumes the asset's front maps to −y after OBJ import.
3. **Live VLM checks.** Run `scripts/live_gemini_check.py` to confirm semantic verification and reference-image handling with the real model, and record the agreement rate for the report.
4. **Optional semantic gating.** The VLM verdict is currently advisory. Feeding confident disagreements back into refinement is a small change in the controller, if wanted after measuring VLM reliability.
5. **Manual qualitative review** (proposal §9) of a sample of generated scenes.
