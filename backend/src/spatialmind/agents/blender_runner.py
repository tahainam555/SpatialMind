"""Runs the headless Blender construction script and checks what Blender actually built.

Blender is optional: without ``BLENDER_PATH`` the pipeline still produces the verified
``spatialmind.scene/v1`` payload and the browser 3D preview, and the render stage reports
``skipped``. With Blender installed, the final scene is built, rendered and saved as a
``.blend`` file, and Blender's measured bounding boxes are compared with the plan.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

SCRIPT = Path(__file__).resolve().parents[1] / "blender" / "build_scene.py"
RUN_ID_RE = re.compile(r"^[0-9a-f]{12}$")
CONSTRUCTION_TOLERANCE = 0.03  # metres between planned and built bounding boxes


class RenderResult(BaseModel):
    status: Literal["skipped", "rendered", "failed"]
    message: str
    run_id: str | None = None
    renders: list[str] = Field(default_factory=list)
    blend_file: str | None = None
    blender_version: str | None = None
    construction_issues: list[str] = Field(default_factory=list)
    duration_ms: float = 0.0


def planned_bbox(obj: dict[str, Any]) -> tuple[list[float], list[float]]:
    """World-space AABB the plan expects for one payload object."""
    w, d, h = obj["dimensions"]
    if int(obj["rotation_z_deg"]) % 180 == 90:
        w, d = d, w
    x, y, z = obj["location"]
    return [x - w / 2, y - d / 2, z], [x + w / 2, y + d / 2, z + h]


def compare_construction(
    scene: dict[str, Any], measured: dict[str, dict[str, list[float]]]
) -> list[str]:
    """Differences between the verified plan and Blender's measured geometry."""
    issues: list[str] = []
    for obj in scene["objects"]:
        got = measured.get(obj["id"])
        if got is None:
            issues.append(f"{obj['id']} was not built")
            continue
        lo, hi = planned_bbox(obj)
        err = max(
            max(abs(a - b) for a, b in zip(lo, got["min"], strict=True)),
            max(abs(a - b) for a, b in zip(hi, got["max"], strict=True)),
        )
        if err > CONSTRUCTION_TOLERANCE:
            issues.append(f"{obj['id']} built {err:.3f} m away from its planned box")
    return issues


Runner = Callable[..., "subprocess.CompletedProcess[str]"]


class BlenderRunner:
    def __init__(
        self,
        blender_path: str,
        render_dir: str | Path = "renders",
        timeout_s: int = 300,
        runner: Runner = subprocess.run,
    ) -> None:
        self.blender_path = blender_path
        self.render_dir = Path(render_dir)
        self.timeout_s = timeout_s
        self._run = runner

    @property
    def available(self) -> bool:
        if not self.blender_path:
            return False
        return Path(self.blender_path).is_file() or shutil.which(self.blender_path) is not None

    def output_dir(self, run_id: str) -> Path:
        if not RUN_ID_RE.match(run_id):
            raise ValueError("invalid run id")
        return self.render_dir / run_id

    def render(self, scene: dict[str, Any]) -> RenderResult:
        if not self.available:
            return RenderResult(
                status="skipped", message="Blender not configured (set BLENDER_PATH)"
            )
        started = time.perf_counter()
        run_id = uuid.uuid4().hex[:12]
        out = self.output_dir(run_id)
        out.mkdir(parents=True, exist_ok=True)
        scene_file = out / "scene.json"
        scene_file.write_text(json.dumps(scene, indent=2), encoding="utf-8")
        cmd = [
            self.blender_path,
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "-P",
            str(SCRIPT),
            "--",
            str(scene_file),
            str(out),
        ]

        def elapsed() -> float:
            return round((time.perf_counter() - started) * 1000, 2)

        try:
            proc = self._run(cmd, capture_output=True, text=True, timeout=self.timeout_s)
        except subprocess.TimeoutExpired:
            return RenderResult(
                status="failed",
                message=f"Blender timed out after {self.timeout_s}s",
                run_id=run_id,
                duration_ms=elapsed(),
            )
        except OSError as exc:
            return RenderResult(
                status="failed", message=f"could not start Blender: {exc}", duration_ms=elapsed()
            )
        report_file = out / "report.json"
        if proc.returncode != 0 or not report_file.is_file():
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-5:]
            return RenderResult(
                status="failed",
                message="Blender exited with an error: " + " | ".join(tail),
                run_id=run_id,
                duration_ms=elapsed(),
            )
        report = json.loads(report_file.read_text(encoding="utf-8"))
        return RenderResult(
            status="rendered",
            message=f"built {len(report.get('objects', {}))} objects in Blender",
            run_id=run_id,
            renders=list(report.get("renders", [])),
            blend_file=report.get("blend_file"),
            blender_version=report.get("blender_version"),
            construction_issues=compare_construction(scene, report.get("objects", {})),
            duration_ms=elapsed(),
        )
