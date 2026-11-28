"""Iteration 2: reference-image input (Agent 1) and VLM semantic verification (Agent 4)."""

import base64
import json
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

import pytest

from spatialmind.agents.llm import GeminiProvider, ImageInput, MockProvider
from spatialmind.agents.planner import plan
from spatialmind.agents.semantic import SemanticVerifier, describe_relation
from spatialmind.agents.understanding import UnderstandingAgent
from spatialmind.controller.pipeline import Pipeline, Stage
from spatialmind.rendering.topdown import render_topdown_png
from spatialmind.schemas import Constraint, ConstraintType, ObjectRequest, SceneSpec, Wall

PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
PROMPT = "A bedroom with a bed, two nightstands beside the bed and a wardrobe opposite the bed."


class FakeVision:
    """Vision-capable provider returning scripted answers and recording the images it saw."""

    name = "fakevision"
    supports_vision = True

    def __init__(self, *answers: str, error: Exception | None = None) -> None:
        self.answers = list(answers)
        self.error = error
        self.images: list[Sequence[ImageInput]] = []
        self.prompts: list[str] = []

    def generate_json(self, system: str, prompt: str, images: Sequence[ImageInput] = ()) -> str:
        self.images.append(images)
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.answers.pop(0)


def spec_and_memory() -> tuple[SceneSpec, Any]:
    spec = UnderstandingAgent(MockProvider()).understand(PROMPT)
    return spec, plan(spec)


# -- images ---------------------------------------------------------------------------


def test_image_input_from_data_url() -> None:
    url = "data:image/png;base64," + base64.b64encode(PNG_1PX).decode()
    img = ImageInput.from_data_url(url)
    assert img.mime_type == "image/png" and img.data == PNG_1PX
    bare = ImageInput.from_data_url(base64.b64encode(PNG_1PX).decode())
    assert bare.mime_type == "image/png"


@pytest.mark.parametrize(
    "value",
    [
        "data:image/gif;base64,R0lGOD",
        "data:image/png;base64,***not-base64***",
        "data:image/png;base64,",
    ],
)
def test_image_input_rejects_bad_data(value: str) -> None:
    with pytest.raises(ValueError):
        ImageInput.from_data_url(value)


def test_image_input_rejects_huge_images() -> None:
    big = base64.b64encode(b"x" * (4 * 1024 * 1024 + 1)).decode()
    with pytest.raises(ValueError, match="4 MB"):
        ImageInput.from_data_url("data:image/png;base64," + big)


def test_gemini_provider_sends_image_parts() -> None:
    calls: dict[str, Any] = {}

    def generate_content(**kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return SimpleNamespace(text='{"objects": [{"category": "bed"}]}')

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    provider = GeminiProvider("key", "m", client=client)
    provider.generate_json("sys", "a bed", [ImageInput(PNG_1PX)])
    assert isinstance(calls["contents"], list) and len(calls["contents"]) == 2
    assert calls["contents"][-1] == "a bed"


def test_understanding_forwards_the_reference_image() -> None:
    fake = FakeVision(json.dumps({"objects": [{"category": "sofa"}], "room_type": "living_room"}))
    spec = UnderstandingAgent(fake).understand("a room like this photo", image=ImageInput(PNG_1PX))
    assert spec.room_type.value == "living_room"
    assert len(fake.images[0]) == 1


def test_pipeline_reports_whether_the_image_was_used() -> None:
    ignored = Pipeline(MockProvider()).run(PROMPT, image=ImageInput(PNG_1PX))
    assert ignored.reference_image == "ignored"
    assert "reference image ignored" in ignored.trace[0].summary
    answer = json.dumps({"objects": [{"category": "bed"}]})
    used = Pipeline(FakeVision(answer)).run("a bed", image=ImageInput(PNG_1PX))
    assert used.reference_image == "used"
    assert Pipeline(MockProvider()).run(PROMPT).reference_image == "none"


# -- rendering + semantic verification ------------------------------------------------


def test_topdown_render_is_a_png() -> None:
    _, memory = spec_and_memory()
    png = render_topdown_png(memory)
    assert png.startswith(b"\x89PNG") and len(png) > 1000


def test_oracle_mode_mirrors_geometry() -> None:
    spec, memory = spec_and_memory()
    report = SemanticVerifier(MockProvider()).verify(PROMPT, spec, memory)
    assert report.verifier == "geometric-oracle" and report.status == "ok"
    assert len(report.results) == 2 and all(r.agrees and r.satisfied for r in report.results)
    assert report.image_png_b64


def test_no_relations_is_skipped() -> None:
    spec = SceneSpec(objects=[ObjectRequest(category="bed")])
    report = SemanticVerifier(MockProvider()).verify("a bed", spec, plan(spec))
    assert report.status == "skipped" and not report.results


def test_vlm_answers_are_compared_with_geometry() -> None:
    spec, memory = spec_and_memory()
    answer = {
        "results": [
            {"index": 1, "satisfied": True, "confidence": 0.9, "reason": "side by side"},
            {"index": 2, "satisfied": False, "confidence": 0.6, "reason": "looks offset"},
        ]
    }
    fake = FakeVision("```json\n" + json.dumps(answer) + "\n```")
    report = SemanticVerifier(fake).verify(PROMPT, spec, memory)
    assert report.verifier == "fakevision-vision" and report.status == "ok"
    assert [r.agrees for r in report.results] == [True, False]
    assert report.agreement == 0.5
    assert fake.images[0][0].data.startswith(b"\x89PNG")
    assert "1. The nightstand is beside" in fake.prompts[0]


def test_vlm_partial_list_answer() -> None:
    spec, memory = spec_and_memory()
    fake = FakeVision(json.dumps([{"index": 2, "satisfied": True}]))
    report = SemanticVerifier(fake).verify(PROMPT, spec, memory)
    assert len(report.results) == 1 and "1 unanswered" in report.message


@pytest.mark.parametrize(
    "fake",
    [
        FakeVision("not json"),
        FakeVision(json.dumps({"results": []})),
        FakeVision(error=ConnectionError("quota")),
    ],
)
def test_vlm_failures_never_break_the_run(fake: FakeVision) -> None:
    spec, memory = spec_and_memory()
    assert SemanticVerifier(fake).verify(PROMPT, spec, memory).status == "failed"


def test_describe_relation_phrases() -> None:
    wall = Constraint(type=ConstraintType.AGAINST_WALL, subject="bed", wall=Wall.NORTH)
    assert describe_relation(wall) == "The bed stands against the north wall."
    on = Constraint(type=ConstraintType.ON, subject="table_lamp", target="nightstand")
    assert describe_relation(on) == "The table lamp rests on top of the nightstand."


def test_pipeline_semantic_stage() -> None:
    result = Pipeline(MockProvider()).run(PROMPT, semantic_check=True)
    assert result.semantic is not None and result.semantic.status == "ok"
    assert Stage.SEMANTIC_VERIFY in [s.stage for s in result.trace]
    skipped = Pipeline(MockProvider()).run("a bedroom with a bed", semantic_check=True)
    assert skipped.semantic is not None and skipped.semantic.status == "skipped"
