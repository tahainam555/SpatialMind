"""Iteration 2: evaluation harness and the new HTTP endpoints."""

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import spatialmind.evaluation as evaluation
import spatialmind.main as main_module
from spatialmind import __version__
from spatialmind.agents.blender_runner import BlenderRunner
from spatialmind.agents.llm import MockProvider
from spatialmind.controller.pipeline import Pipeline
from spatialmind.evaluation import (
    BENCHMARK,
    BenchmarkCase,
    check,
    evaluate,
    to_markdown,
)
from spatialmind.main import create_app, get_pipeline

SUBSET = (BENCHMARK[0], BENCHMARK[4])
PNG = base64.b64encode(
    base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    )
).decode()


def test_benchmark_covers_all_room_types() -> None:
    assert {c.room_type for c in BENCHMARK} == {"bedroom", "living_room", "office"}
    assert len({c.id for c in BENCHMARK}) == len(BENCHMARK)


def test_evaluation_compares_systems() -> None:
    report = evaluate(Pipeline(MockProvider()), SUBSET)
    by_system = {s.system: s for s in report.summaries}
    assert set(by_system) == set(evaluation.SYSTEMS)
    assert by_system["full"].pass_rate == 1.0 and by_system["full"].relation_satisfaction == 1.0
    assert by_system["baseline"].collisions > by_system["full"].collisions
    assert by_system["single_pass+fault"].pass_rate == 0.0
    assert by_system["full+fault"].pass_rate == 1.0
    assert report.refinement.repaired == report.refinement.faulted_runs == 2
    assert report.refinement.mean_score_after > report.refinement.mean_score_before
    assert check(report) == []
    md = to_markdown(report)
    assert "| full |" in md and "Refinement effectiveness" in md


def test_evaluation_records_errors_and_check_fails() -> None:
    bad = BenchmarkCase("bad", "bedroom", "make it nice please")
    report = evaluate(Pipeline(MockProvider()), (bad,))
    assert report.errors and report.errors[0].case_id == "bad"
    assert check(report) and "## Errors" in to_markdown(report)


def test_full_benchmark_passes_the_regression_gate() -> None:
    """The CI gate: every prepared prompt is solved and every injected fault repaired."""
    assert check(evaluate(Pipeline(MockProvider()))) == []


def test_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(evaluation, "BENCHMARK", SUBSET)
    out_json, out_md = tmp_path / "r.json", tmp_path / "r.md"
    code = evaluation.main(
        ["--provider", "mock", "--json", str(out_json), "--markdown", str(out_md), "--check"]
    )
    assert code == 0 and out_json.is_file() and "| full |" in out_md.read_text()
    assert evaluation.main([]) == 0  # configured provider (mock in tests)


def test_cli_check_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(evaluation, "BENCHMARK", (BenchmarkCase("bad", "bedroom", "nothing"),))
    assert evaluation.main(["--provider", "mock", "--check"]) == 1


# -- HTTP -----------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    app = create_app(static_dir="")
    pipeline = Pipeline(MockProvider(), blender=BlenderRunner("", tmp_path))
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    return TestClient(app)


def test_health_reports_capabilities(client: TestClient) -> None:
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["version"] == __version__
    assert body["vision"] is False and body["blender"] is False


def test_health_survives_bad_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> Pipeline:
        raise RuntimeError("LLM_PROVIDER=gemini requires GEMINI_API_KEY")

    monkeypatch.setattr(main_module, "get_pipeline", broken)
    body = TestClient(create_app(static_dir="")).get("/health").json()
    assert body["status"] == "ok" and "GEMINI_API_KEY" in body["degraded"]


def test_generate_runs_semantic_check_and_accepts_images(client: TestClient) -> None:
    prompt = main_module.EXAMPLES[4]
    body = client.post("/api/generate", json={"prompt": prompt}).json()
    assert body["passed"] and body["semantic"]["verifier"] == "geometric-oracle"
    assert body["render"] is None
    with_image = client.post(
        "/api/generate",
        json={"prompt": prompt, "reference_image": f"data:image/png;base64,{PNG}"},
    ).json()
    assert with_image["reference_image"] == "ignored"
    bad = {"prompt": prompt, "reference_image": "data:image/gif;base64,AAAA"}
    assert client.post("/api/generate", json=bad).status_code == 422


def test_catalog_assets_benchmark_endpoints(client: TestClient) -> None:
    lamp = next(c for c in client.get("/api/catalog").json() if c["category"] == "table_lamp")
    assert lamp["supported_on"] == ["nightstand", "desk", "dresser"]
    assets = client.get("/api/assets").json()
    assert assets["external_by_category"] == {} and assets["total"] >= 13
    assert len(client.get("/api/benchmark").json()) == len(BENCHMARK)


def test_evaluate_endpoint(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main_module, "BENCHMARK", SUBSET)
    body = client.post("/api/evaluate", json={}).json()
    assert body["provider"] == "mock" and body["cases"] == 2
    configured = client.post("/api/evaluate", json={"use_configured_provider": True}).json()
    assert configured["cases"] == 2


def test_render_files_are_served_safely(tmp_path: Path) -> None:
    app = create_app(static_dir="")
    blender = BlenderRunner("", tmp_path)
    app.dependency_overrides[get_pipeline] = lambda: Pipeline(MockProvider(), blender=blender)
    client = TestClient(app)
    run = tmp_path / "abcdef123456"
    run.mkdir()
    (run / "topdown.png").write_bytes(b"\x89PNG")
    assert client.get("/api/renders/abcdef123456/topdown.png").content == b"\x89PNG"
    assert client.get("/api/renders/abcdef123456/perspective.png").status_code == 404
    assert client.get("/api/renders/abcdef123456/secret.txt").status_code == 404
    assert client.get("/api/renders/not-a-run-id/topdown.png").status_code == 404
    app.dependency_overrides[get_pipeline] = lambda: Pipeline(MockProvider())
    assert client.get("/api/renders/abcdef123456/topdown.png").status_code == 404
