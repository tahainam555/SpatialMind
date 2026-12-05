"""Evaluation harness (proposal §9, "Testing and Validation Plan").

Runs a prepared prompt suite covering the three supported room types through several systems
and reports the proposal's functional criteria:

* object completeness - all requested objects were placed;
* relation satisfaction - the user's requested relations hold in the final layout;
* collision / boundary / clearance (and door/window, support) violation counts;
* refinement effectiveness - constraint satisfaction after the verify-replan loop vs. before.

Systems compared (each case is *understood once*, so all systems plan the same spec):

* ``baseline``          single pass, no spatial memory, no verification, no refinement;
* ``single_pass``       planner with spatial memory, verification but no refinement loop;
* ``full``              the complete closed loop (memory + verification + refinement);
* ``single_pass+fault`` / ``full+fault``  a deliberately corrupted layout, without / with the
  refinement loop - this isolates what the loop repairs.

The baseline is a sanity check that the loop improves output quality, not a research claim.

CLI::

    python -m spatialmind.evaluation [--provider mock|gemini] [--json out.json]
                                     [--markdown out.md] [--check]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from spatialmind.agents.llm import LLMProvider, MockProvider, build_provider
from spatialmind.agents.planner import baseline_plan
from spatialmind.agents.understanding import UnderstandingError
from spatialmind.config import Settings, get_settings
from spatialmind.controller.pipeline import Pipeline
from spatialmind.geometry.verifier import VerificationReport, verify
from spatialmind.schemas import SceneSpec

SYSTEMS = ("baseline", "single_pass", "full", "single_pass+fault", "full+fault")
FULL_ITERATIONS = 3


@dataclass(frozen=True)
class BenchmarkCase:
    id: str
    room_type: str
    prompt: str
    room_width: float | None = None
    room_depth: float | None = None


BENCHMARK: tuple[BenchmarkCase, ...] = (
    BenchmarkCase(
        "bedroom-proposal",
        "bedroom",
        "A modern bedroom with a double bed against the north wall, two nightstands beside "
        "the bed, a wardrobe opposite the bed, and a study desk near the window.",
    ),
    BenchmarkCase(
        "bedroom-basic",
        "bedroom",
        "Create a bedroom with a bed, desk and wardrobe, with the desk near the window and "
        "enough space for movement.",
    ),
    BenchmarkCase(
        "bedroom-full",
        "bedroom",
        "A bedroom with a double bed, two nightstands, a wardrobe and a desk with a chair. "
        "Keep the desk near the window and away from the bed.",
    ),
    BenchmarkCase(
        "bedroom-lamps",
        "bedroom",
        "A cozy bedroom with a bed, two nightstands beside the bed with a lamp on each "
        "nightstand, a dresser and a wardrobe.",
        room_width=4.5,
    ),
    BenchmarkCase(
        "living-basic",
        "living_room",
        "A living room with a sofa, a coffee table, a tv stand and an armchair.",
    ),
    BenchmarkCase(
        "living-facing",
        "living_room",
        "A living room with a sofa facing the tv stand, a coffee table near the sofa, an "
        "armchair and a bookshelf against the west wall.",
    ),
    BenchmarkCase(
        "living-two-armchairs",
        "living_room",
        "A scandinavian living room with a couch, two armchairs, a coffee table and a tv unit "
        "away from the couch.",
        room_width=5.5,
    ),
    BenchmarkCase(
        "office-basic",
        "office",
        "A small study with a desk, a chair, a bookshelf and a filing cabinet. Desk near the "
        "window.",
    ),
    BenchmarkCase(
        "office-lamp",
        "office",
        "A minimalist home office with a desk near the window, a chair facing the desk, a desk "
        "lamp on the desk and two bookshelves.",
    ),
    BenchmarkCase(
        "office-cabinet",
        "office",
        "An office with a desk, a chair, a filing cabinet beside the desk and a bookshelf "
        "opposite the desk.",
        room_width=4.0,
        room_depth=4.0,
    ),
)


class RunMetrics(BaseModel):
    case_id: str
    room_type: str
    system: str
    objects_requested: int
    objects_placed: int
    completeness: float
    relations_total: int
    relations_satisfied: int
    relation_satisfaction: float
    collisions: int
    boundary_violations: int
    clearance_violations: int
    opening_blocks: int
    support_violations: int
    hard_violations: int
    passed: bool
    iterations: int
    initial_score: float
    final_score: float
    duration_ms: float


class SystemSummary(BaseModel):
    system: str
    runs: int
    pass_rate: float
    completeness: float
    relation_satisfaction: float
    collisions: int
    boundary_violations: int
    clearance_violations: int
    opening_blocks: int
    support_violations: int
    mean_iterations: float
    mean_score: float
    mean_ms: float


class RefinementSummary(BaseModel):
    faulted_runs: int
    detected: int
    repaired: int
    repaired_without_loop: int
    mean_score_before: float
    mean_score_after: float
    mean_iterations: float


class CaseError(BaseModel):
    case_id: str
    error: str


class EvaluationReport(BaseModel):
    provider: str
    cases: int
    runs: list[RunMetrics]
    summaries: list[SystemSummary]
    refinement: RefinementSummary
    errors: list[CaseError] = Field(default_factory=list)
    duration_ms: float


def _metrics(
    case: BenchmarkCase,
    system: str,
    spec: SceneSpec,
    initial: VerificationReport,
    final: VerificationReport,
    iterations: int,
    duration_ms: float,
) -> RunMetrics:
    requested = sum(o.quantity for o in spec.objects)
    # memory.constraints starts with the user's constraints, then the default design rules
    relations = final.constraint_results[: len(spec.constraints)]
    m = final.metrics
    hard = sum(1 for v in final.violations if v.hard)
    placed = int(m.get("objects_placed", 0))
    return RunMetrics(
        case_id=case.id,
        room_type=case.room_type,
        system=system,
        objects_requested=requested,
        objects_placed=placed,
        completeness=round(min(placed, requested) / requested, 4) if requested else 1.0,
        relations_total=len(relations),
        relations_satisfied=sum(r.satisfied for r in relations),
        relation_satisfaction=(
            round(sum(r.satisfied for r in relations) / len(relations), 4) if relations else 1.0
        ),
        collisions=int(m.get("collisions", 0)),
        boundary_violations=int(m.get("boundary_violations", 0)),
        clearance_violations=int(m.get("clearance_violations", 0)),
        opening_blocks=int(m.get("opening_blocks", 0)),
        support_violations=int(m.get("support_violations", 0)),
        hard_violations=hard,
        passed=final.passed,
        iterations=iterations,
        initial_score=initial.score,
        final_score=final.score,
        duration_ms=round(duration_ms, 2),
    )


def run_case(pipeline: Pipeline, case: BenchmarkCase, spec: SceneSpec) -> list[RunMetrics]:
    out: list[RunMetrics] = []
    t0 = time.perf_counter()
    memory = baseline_plan(spec)
    report = verify(memory)
    out.append(
        _metrics(case, "baseline", spec, report, report, 0, (time.perf_counter() - t0) * 1000)
    )
    for system, iterations, fault in (
        ("single_pass", 0, False),
        ("full", FULL_ITERATIONS, False),
        ("single_pass+fault", 0, True),
        ("full+fault", FULL_ITERATIONS, True),
    ):
        result = pipeline.run_spec(case.prompt, spec, max_iterations=iterations, with_fault=fault)
        out.append(
            _metrics(
                case,
                system,
                spec,
                result.initial_report,
                result.final_report,
                result.iterations,
                result.total_ms,
            )
        )
    return out


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def summarise(runs: list[RunMetrics]) -> list[SystemSummary]:
    out: list[SystemSummary] = []
    for system in SYSTEMS:
        rs = [r for r in runs if r.system == system]
        if not rs:
            continue
        out.append(
            SystemSummary(
                system=system,
                runs=len(rs),
                pass_rate=_mean([float(r.passed) for r in rs]),
                completeness=_mean([r.completeness for r in rs]),
                relation_satisfaction=_mean([r.relation_satisfaction for r in rs]),
                collisions=sum(r.collisions for r in rs),
                boundary_violations=sum(r.boundary_violations for r in rs),
                clearance_violations=sum(r.clearance_violations for r in rs),
                opening_blocks=sum(r.opening_blocks for r in rs),
                support_violations=sum(r.support_violations for r in rs),
                mean_iterations=_mean([float(r.iterations) for r in rs]),
                mean_score=_mean([r.final_score for r in rs]),
                mean_ms=_mean([r.duration_ms for r in rs]),
            )
        )
    return out


def refinement_summary(runs: list[RunMetrics]) -> RefinementSummary:
    full = [r for r in runs if r.system == "full+fault"]
    single = [r for r in runs if r.system == "single_pass+fault"]
    return RefinementSummary(
        faulted_runs=len(full),
        detected=sum(r.initial_score < 1.0 for r in full),
        repaired=sum(r.passed for r in full),
        repaired_without_loop=sum(r.passed for r in single),
        mean_score_before=_mean([r.initial_score for r in full]),
        mean_score_after=_mean([r.final_score for r in full]),
        mean_iterations=_mean([float(r.iterations) for r in full]),
    )


def evaluate(pipeline: Pipeline, cases: tuple[BenchmarkCase, ...] = BENCHMARK) -> EvaluationReport:
    started = time.perf_counter()
    runs: list[RunMetrics] = []
    errors: list[CaseError] = []
    for case in cases:
        try:
            spec = pipeline.understand(case.prompt, case.room_width, case.room_depth)
        except UnderstandingError as exc:
            errors.append(CaseError(case_id=case.id, error=str(exc)))
            continue
        runs.extend(run_case(pipeline, case, spec))
    return EvaluationReport(
        provider=pipeline.provider.name,
        cases=len(cases),
        runs=runs,
        summaries=summarise(runs),
        refinement=refinement_summary(runs),
        errors=errors,
        duration_ms=round((time.perf_counter() - started) * 1000, 2),
    )


def to_markdown(report: EvaluationReport) -> str:
    lines = [
        f"# SpatialMind evaluation ({report.provider} provider, {report.cases} prompts)",
        "",
        "| System | Pass rate | Completeness | Relations met | Collisions | Out of bounds "
        "| Clearance | Door/window | Support | Mean iterations |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in report.summaries:
        lines.append(
            f"| {s.system} | {s.pass_rate:.0%} | {s.completeness:.0%} | "
            f"{s.relation_satisfaction:.0%} | {s.collisions} | {s.boundary_violations} | "
            f"{s.clearance_violations} | {s.opening_blocks} | {s.support_violations} | "
            f"{s.mean_iterations:.2f} |"
        )
    r = report.refinement
    lines += [
        "",
        "## Refinement effectiveness (fault-injected layouts)",
        "",
        f"- Faults detected by verification: {r.detected}/{r.faulted_runs}",
        f"- Repaired with the refinement loop: {r.repaired}/{r.faulted_runs} "
        f"(without the loop: {r.repaired_without_loop}/{r.faulted_runs})",
        f"- Mean verifier score: {r.mean_score_before:.2f} before -> "
        f"{r.mean_score_after:.2f} after ({r.mean_iterations:.2f} iterations on average)",
    ]
    if report.errors:
        lines += ["", "## Errors", ""] + [f"- {e.case_id}: {e.error}" for e in report.errors]
    return "\n".join(lines) + "\n"


def check(report: EvaluationReport) -> list[str]:
    """Regression gate used in CI: the full system must solve and repair every case."""
    problems = [f"{e.case_id}: {e.error}" for e in report.errors]
    for s in report.summaries:
        if s.system in ("full", "full+fault") and s.pass_rate < 1.0:
            failing = [r.case_id for r in report.runs if r.system == s.system and not r.passed]
            problems.append(f"{s.system} failed on {', '.join(failing)}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the SpatialMind evaluation suite.")
    parser.add_argument("--provider", choices=("mock", "gemini"), default=None)
    parser.add_argument("--json", type=Path, default=None, help="write the full report as JSON")
    parser.add_argument("--markdown", type=Path, default=None, help="write the summary as MD")
    parser.add_argument("--check", action="store_true", help="exit 1 if the full system fails")
    args = parser.parse_args(argv)

    settings: Settings = get_settings()
    provider: LLMProvider
    if args.provider == "mock":
        provider = MockProvider()
    elif args.provider == "gemini":
        provider = build_provider(settings.model_copy(update={"llm_provider": "gemini"}))
    else:
        provider = build_provider(settings)
    report = evaluate(Pipeline(provider), BENCHMARK)
    md = to_markdown(report)
    print(md)
    if args.json:
        args.json.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    if args.markdown:
        args.markdown.write_text(md, encoding="utf-8")
    if args.check:
        problems = check(report)
        for p in problems:
            print(f"CHECK FAILED: {p}", file=sys.stderr)
        return 1 if problems else 0
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


__all__ = ["BENCHMARK", "BenchmarkCase", "EvaluationReport", "evaluate", "json"]
