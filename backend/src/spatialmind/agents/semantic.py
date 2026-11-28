"""Semantic verification (VLM half of Agent 4).

The constructed scene is rendered and shown to the vision-language model together with the
user's original request, and the model is asked whether each requested spatial relationship
holds (proposal §7, "Semantic verification"). This gives the VLM a role at both ends of the
pipeline: understanding the request and checking the result.

Design decision: deterministic geometry stays authoritative for pass/fail. The VLM verdict is
reported next to the geometric verdict for every relation (with an agreement rate), so a
hallucinated "looks wrong" can never send the refinement loop into oscillation, while genuine
disagreements are surfaced for review.

With a provider that cannot see images (the offline mock), the verifier reports the geometric
evaluation of the same relations and labels itself ``geometric-oracle``.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from spatialmind.agents.llm import ImageInput, LLMProvider, supports_vision
from spatialmind.geometry.verifier import evaluate_constraint
from spatialmind.memory import SpatialMemory
from spatialmind.rendering.topdown import render_topdown_png
from spatialmind.schemas import Constraint, ConstraintType, SceneSpec

_PHRASES: dict[ConstraintType, str] = {
    ConstraintType.NEAR: "The {s} is near the {t}.",
    ConstraintType.AWAY_FROM: "The {s} is placed away from the {t}.",
    ConstraintType.BESIDE: "The {s} is beside (side by side with) the {t}.",
    ConstraintType.OPPOSITE: "The {s} is opposite the {t}, across the room, facing it.",
    ConstraintType.FACING: "The {s} faces towards the {t}.",
    ConstraintType.ON: "The {s} rests on top of the {t}.",
}

SYSTEM_PROMPT = (
    "You are the verification agent of an indoor layout system. You will see a top-down floor "
    "plan: north is at the top, each rectangle is a piece of furniture labelled with its id "
    "(e.g. bed_1; small items are labelled just outside their rectangle), the black arrow "
    "inside it points the way its front faces, orange wall segments are doors and blue wall "
    "segments are windows. A filled circle inside a rectangle is an item resting on top of it; "
    "it is listed as '+ id' under that rectangle's label. For every numbered statement decide "
    "whether it is true "
    "in the image. Return ONLY JSON: "
    '{"results": [{"index": 1, "satisfied": true, "confidence": 0.9, "reason": "short"}]}'
)


def describe_relation(c: Constraint) -> str:
    s = c.subject.replace("_", " ")
    if c.type == ConstraintType.AGAINST_WALL:
        wall = f"{c.wall.value} " if c.wall else ""
        return f"The {s} stands against the {wall}wall."
    t = (c.target or "").replace("_", " ")
    return _PHRASES[c.type].format(s=s, t=t)


class SemanticResult(BaseModel):
    constraint: str
    statement: str
    satisfied: bool
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str
    geometric: bool
    agrees: bool


class SemanticReport(BaseModel):
    verifier: str
    status: Literal["ok", "skipped", "failed"]
    message: str
    results: list[SemanticResult] = Field(default_factory=list)
    agreement: float = 1.0
    image_png_b64: str | None = None


class _VlmItem(BaseModel):
    index: int
    satisfied: bool
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    reason: str = ""


class _VlmAnswer(BaseModel):
    results: list[_VlmItem]


def checkable_relations(spec: SceneSpec) -> list[Constraint]:
    """User-stated relations the VLM can judge from a plan view (clearance is metric-only)."""
    return [c for c in spec.constraints if c.type != ConstraintType.CLEARANCE]


def _parse(raw: str) -> _VlmAnswer:
    text = raw.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    data = json.loads(text)
    if isinstance(data, list):
        data = {"results": data}
    return _VlmAnswer.model_validate(data)


class SemanticVerifier:
    def __init__(self, provider: LLMProvider) -> None:
        self.provider = provider

    @property
    def name(self) -> str:
        return (
            f"{self.provider.name}-vision" if supports_vision(self.provider) else "geometric-oracle"
        )

    def verify(self, prompt: str, spec: SceneSpec, memory: SpatialMemory) -> SemanticReport:
        relations = checkable_relations(spec)
        png = render_topdown_png(memory)
        image_b64 = base64.b64encode(png).decode("ascii")
        if not relations:
            return SemanticReport(
                verifier=self.name,
                status="skipped",
                message="the request states no spatial relations to check",
                image_png_b64=image_b64,
            )
        geometric = [evaluate_constraint(memory, c).satisfied for c in relations]
        statements = [describe_relation(c) for c in relations]

        if not supports_vision(self.provider):
            results = [
                SemanticResult(
                    constraint=c.describe(),
                    statement=st,
                    satisfied=g,
                    confidence=1.0,
                    reason="offline mode: mirrors the geometric evaluation",
                    geometric=g,
                    agrees=True,
                )
                for c, st, g in zip(relations, statements, geometric, strict=True)
            ]
            return SemanticReport(
                verifier=self.name,
                status="ok",
                message="no vision model configured; geometric oracle used",
                results=results,
                image_png_b64=image_b64,
            )

        numbered = "\n".join(f"{i}. {st}" for i, st in enumerate(statements, 1))
        question = f"Original request: {prompt}\n\nStatements:\n{numbered}"
        try:
            raw = self.provider.generate_json(
                SYSTEM_PROMPT, question, [ImageInput(png, "image/png")]
            )
            answer = _parse(raw)
        except (ValueError, ValidationError) as exc:
            return SemanticReport(
                verifier=self.name,
                status="failed",
                message=f"could not parse the VLM answer: {exc}",
                image_png_b64=image_b64,
            )
        except Exception as exc:  # network / quota: semantic check must never break the run
            return SemanticReport(
                verifier=self.name,
                status="failed",
                message=f"VLM call failed: {exc}",
                image_png_b64=image_b64,
            )

        by_index = {item.index: item for item in answer.results}
        results = []
        for i, (c, st, g) in enumerate(zip(relations, statements, geometric, strict=True), 1):
            item = by_index.get(i)
            if item is None:
                continue
            results.append(
                SemanticResult(
                    constraint=c.describe(),
                    statement=st,
                    satisfied=item.satisfied,
                    confidence=item.confidence,
                    reason=item.reason or "-",
                    geometric=g,
                    agrees=item.satisfied == g,
                )
            )
        agreement = sum(r.agrees for r in results) / len(results) if results else 0.0
        missing = len(relations) - len(results)
        message = f"VLM judged {len(results)}/{len(relations)} relations"
        if missing:
            message += f" ({missing} unanswered)"
        return SemanticReport(
            verifier=self.name,
            status="ok" if results else "failed",
            message=message,
            results=results,
            agreement=round(agreement, 4),
            image_png_b64=image_b64,
        )
