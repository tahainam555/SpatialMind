"""Deterministic workflow controller.

An explicit state machine drives the pipeline:

    UNDERSTAND -> PLAN -> CONSTRUCT -> VERIFY --------------> SEMANTIC_VERIFY -> RENDER -> DONE
                            ^             |  (violations and
                            +-- REPLAN <--+   budget left)

This is deliberately *not* an LLM agent: the dependency structure between the four agents is
known in advance, so a plain controller is easier to debug, test and evaluate.

SEMANTIC_VERIFY (VLM check of the requested relations) and RENDER (headless Blender build of
the final scene) run once on the final layout: they are the expensive steps, and the geometric
verifier inside the loop is authoritative for pass/fail.
"""

from __future__ import annotations

import math
import time
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

from spatialmind.agents.blender_runner import BlenderRunner, RenderResult
from spatialmind.agents.construction import construct_scene
from spatialmind.agents.llm import ImageInput, LLMProvider, supports_vision
from spatialmind.agents.planner import plan, replan
from spatialmind.agents.semantic import SemanticReport, SemanticVerifier
from spatialmind.agents.understanding import UnderstandingAgent
from spatialmind.assets import AssetLibrary
from spatialmind.geometry.verifier import VerificationReport, verify
from spatialmind.memory import SpatialMemory
from spatialmind.schemas import SceneSpec


class Stage(str, Enum):
    UNDERSTAND = "understand"
    PLAN = "plan"
    INJECT_FAULT = "inject_fault"
    CONSTRUCT = "construct"
    VERIFY = "verify"
    REPLAN = "replan"
    SEMANTIC_VERIFY = "semantic_verify"
    RENDER = "render"
    DONE = "done"


class TraceStep(BaseModel):
    stage: Stage
    iteration: int
    duration_ms: float
    summary: str
    passed: bool | None = None


class GenerationResult(BaseModel):
    prompt: str
    provider: str
    spec: SceneSpec
    memory: dict[str, Any]
    scene: dict[str, Any]
    initial_report: VerificationReport
    final_report: VerificationReport
    iterations: int
    passed: bool
    refined: bool = Field(description="True if refinement fixed a layout that initially failed")
    fault_injected: str | None = None
    reference_image: Literal["none", "used", "ignored"] = "none"
    semantic: SemanticReport | None = None
    render: RenderResult | None = None
    trace: list[TraceStep]
    total_ms: float


def inject_fault(memory: SpatialMemory) -> str | None:
    """Evaluation aid (proposal slide 11): deliberately corrupt a valid layout.

    Moves the last-placed floor object onto the first-placed one (anything resting on the moved
    object moves with it) so verification has a known violation to detect and the refinement
    loop has something to repair. Deterministic; returns None if no real fault can be made.
    """
    floor = [o for o in memory.objects.values() if o.supported_by is None]
    if len(floor) < 2:
        return None
    anchor = floor[0]
    victim = next(
        (o for o in reversed(floor[1:]) if math.hypot(o.x - anchor.x, o.y - anchor.y) > 1e-6),
        None,
    )
    if victim is None:
        return None
    dx, dy = anchor.x - victim.x, anchor.y - victim.y
    for obj in list(memory.objects.values()):
        if obj.id == victim.id or obj.supported_by == victim.id:
            memory.objects[obj.id] = obj.model_copy(update={"x": obj.x + dx, "y": obj.y + dy})
    memory.log("fault", f"moved {victim.id} onto {anchor.id}")
    return f"{victim.id} moved onto {anchor.id}"


class _Tracer:
    """Collects one timed TraceStep per controller state."""

    def __init__(self) -> None:
        self.steps: list[TraceStep] = []
        self._t0 = time.perf_counter()

    def start(self) -> None:
        self._t0 = time.perf_counter()

    def record(
        self, stage: Stage, iteration: int, summary: str, passed: bool | None = None
    ) -> None:
        elapsed_ms = (time.perf_counter() - self._t0) * 1000
        self.steps.append(
            TraceStep(
                stage=stage,
                iteration=iteration,
                duration_ms=round(elapsed_ms, 2),
                summary=summary,
                passed=passed,
            )
        )


class Pipeline:
    def __init__(
        self,
        provider: LLMProvider,
        library: AssetLibrary | None = None,
        blender: BlenderRunner | None = None,
    ) -> None:
        self.provider = provider
        self.agent = UnderstandingAgent(provider)
        self.semantic = SemanticVerifier(provider)
        self.library = library or AssetLibrary()
        self.blender = blender

    def understand(
        self,
        prompt: str,
        room_width: float | None = None,
        room_depth: float | None = None,
        image: ImageInput | None = None,
    ) -> SceneSpec:
        return self.agent.understand(prompt, room_width, room_depth, image=image)

    def run(
        self,
        prompt: str,
        room_width: float | None = None,
        room_depth: float | None = None,
        max_iterations: int = 3,
        with_fault: bool = False,
        image: ImageInput | None = None,
        semantic_check: bool = False,
        render: bool = True,
    ) -> GenerationResult:
        started = time.perf_counter()
        tracer = _Tracer()

        # UNDERSTAND
        tracer.start()
        use_image = image is not None and supports_vision(self.provider)
        spec = self.understand(prompt, room_width, room_depth, image if use_image else None)
        wanted = sum(o.quantity for o in spec.objects)
        summary = f"{spec.room_type.value}: {wanted} objects, {len(spec.constraints)} constraints"
        reference: Literal["none", "used", "ignored"] = "none"
        if image is not None:
            reference = "used" if use_image else "ignored"
            summary += f" (reference image {reference})"
        tracer.record(Stage.UNDERSTAND, 0, summary)

        return self._run_from_spec(
            prompt,
            spec,
            tracer,
            started,
            max_iterations=max_iterations,
            with_fault=with_fault,
            semantic_check=semantic_check,
            render=render,
            reference=reference,
        )

    def run_spec(
        self,
        prompt: str,
        spec: SceneSpec,
        max_iterations: int = 3,
        with_fault: bool = False,
        semantic_check: bool = False,
        render: bool = False,
    ) -> GenerationResult:
        """Run planning onwards for an already-understood request (used by the evaluation)."""
        return self._run_from_spec(
            prompt,
            spec,
            _Tracer(),
            time.perf_counter(),
            max_iterations=max_iterations,
            with_fault=with_fault,
            semantic_check=semantic_check,
            render=render,
        )

    def _run_from_spec(
        self,
        prompt: str,
        spec: SceneSpec,
        tracer: _Tracer,
        started: float,
        *,
        max_iterations: int,
        with_fault: bool,
        semantic_check: bool,
        render: bool,
        reference: Literal["none", "used", "ignored"] = "none",
    ) -> GenerationResult:
        wanted = sum(o.quantity for o in spec.objects)

        # PLAN
        tracer.start()
        memory = plan(spec)
        tracer.record(Stage.PLAN, 0, f"placed {len(memory.objects)}/{wanted} objects")

        fault: str | None = None
        if with_fault:
            tracer.start()
            fault = inject_fault(memory)
            tracer.record(Stage.INJECT_FAULT, 0, fault or "not enough objects to inject a fault")

        # CONSTRUCT -> VERIFY -> (REPLAN)*
        initial: VerificationReport | None = None
        iteration = 0
        while True:
            tracer.start()
            scene = construct_scene(memory, spec.style, self.library)
            tracer.record(
                Stage.CONSTRUCT, iteration, f"scene payload with {len(scene['objects'])} objects"
            )

            tracer.start()
            report = verify(memory)
            if initial is None:
                initial = report
            hard = sum(1 for v in report.violations if v.hard)
            verdict = (
                "all checks passed"
                if report.passed
                else f"{len(report.violations)} violations ({hard} geometric)"
            )
            tracer.record(Stage.VERIFY, iteration, verdict, passed=report.passed)

            if report.passed or iteration >= max_iterations:
                break

            tracer.start()
            replan(memory, report)
            iteration += 1
            detail = next(
                (e.detail for e in reversed(memory.events) if e.action == "replan"), "re-planned"
            )
            tracer.record(Stage.REPLAN, iteration, detail)

        assert initial is not None  # the loop body always runs at least once

        semantic: SemanticReport | None = None
        if semantic_check:
            tracer.start()
            semantic = self.semantic.verify(prompt, spec, memory)
            if semantic.status == "ok":
                agree = sum(r.agrees for r in semantic.results)
                summary = (
                    f"{semantic.verifier}: {agree}/{len(semantic.results)} relations agree "
                    "with geometry"
                )
            else:
                summary = f"{semantic.verifier}: {semantic.message}"
            tracer.record(Stage.SEMANTIC_VERIFY, iteration, summary)

        rendered: RenderResult | None = None
        if render and self.blender is not None and self.blender.available:
            tracer.start()
            rendered = self.blender.render(scene)
            tracer.record(
                Stage.RENDER,
                iteration,
                rendered.message,
                passed=None if rendered.status != "rendered" else not rendered.construction_issues,
            )

        tracer.start()
        tracer.record(
            Stage.DONE,
            iteration,
            "validated scene" if report.passed else "stopped with remaining violations",
            passed=report.passed,
        )
        return GenerationResult(
            prompt=prompt,
            provider=self.provider.name,
            spec=spec,
            memory=memory.snapshot(),
            scene=scene,
            initial_report=initial,
            final_report=report,
            iterations=iteration,
            passed=report.passed,
            refined=report.passed and not initial.passed,
            fault_injected=fault,
            reference_image=reference,
            semantic=semantic,
            render=rendered,
            trace=tracer.steps,
            total_ms=round((time.perf_counter() - started) * 1000, 2),
        )
