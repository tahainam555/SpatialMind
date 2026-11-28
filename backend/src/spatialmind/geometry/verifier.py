"""Geometric verification (deterministic half of Agent 4) and constraint evaluation.

``verify`` inspects a ``SpatialMemory`` and returns a structured ``VerificationReport``. The
report doubles as machine-readable feedback for the planner's refinement loop: every violation
names the affected objects, carries a severity and a suggested repair action (proposal §7,
"Refinement").
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from spatialmind.catalog import CATALOG
from spatialmind.geometry.boxes import (
    EPS,
    INWARD_NORMAL,
    Box,
    contains,
    door_swing_zone,
    footprint,
    front_vector,
    front_zone,
    opening_segment,
    room_box,
    vertical_overlap,
    wall_gap,
)
from spatialmind.memory import SpatialMemory
from spatialmind.schemas import Constraint, ConstraintType, OpeningKind, PlacedObject, Wall

NEAR_DEFAULT = 1.0  # metres: default maximum gap for NEAR
AWAY_DEFAULT = 1.2  # metres: default minimum gap for AWAY_FROM
BESIDE_DEFAULT = 0.25  # metres: "beside" means adjacent (a nightstand touching the bed)
WALL_TOLERANCE = 0.05  # metres: gap that still counts as "against" a wall
WINDOW_SILL_HEIGHT = 0.9  # objects taller than this block a window they stand in front of
FACING_COS = math.cos(math.radians(45))  # front within 45 degrees of the target direction
SUPPORT_TOLERANCE = 1e-3  # metres: allowed error between elevation and the supporter's top

# Objects that are allowed inside another object's front clearance zone by design.
FRONT_ZONE_EXEMPT: dict[str, frozenset[str]] = {
    "desk": frozenset({"chair"}),
    "sofa": frozenset({"coffee_table", "armchair"}),
    "tv_stand": frozenset({"coffee_table", "sofa", "armchair"}),
    "armchair": frozenset({"coffee_table"}),
}

ViolationKind = Literal[
    "unplaced", "collision", "out_of_bounds", "unsupported", "blocks_door", "blocks_window",
    "clearance", "constraint",
]  # fmt: skip
Severity = Literal["critical", "major", "minor"]

_SEVERITY: dict[str, Severity] = {
    "unplaced": "critical",
    "collision": "critical",
    "out_of_bounds": "critical",
    "unsupported": "critical",
    "blocks_door": "major",
    "blocks_window": "major",
    "clearance": "major",
    "constraint": "minor",
}


def _suggestion(kind: str, objects: list[str]) -> str:
    a = objects[0] if objects else "object"
    b = objects[1] if len(objects) > 1 else "its neighbour"
    return {
        "unplaced": f"free floor space for {a} or enlarge the room",
        "collision": f"re-place {a} and {b} so their footprints no longer overlap",
        "out_of_bounds": f"move {a} fully inside the room",
        "unsupported": f"put {a} on top of a supporting surface",
        "blocks_door": f"move {a} out of the door swing area",
        "blocks_window": f"move {a} away from the window or use a lower object",
        "clearance": f"move {b} out of the free space in front of {a}",
        "constraint": f"re-place {', '.join(objects) or 'the subject'} to satisfy the relation",
    }[kind]


class Violation(BaseModel):
    kind: ViolationKind
    objects: list[str]
    message: str
    magnitude: float = 0.0
    hard: bool = True
    severity: Severity = "major"
    suggestion: str = ""


def _violation(
    kind: ViolationKind, objects: list[str], message: str, magnitude: float = 0.0
) -> Violation:
    return Violation(
        kind=kind,
        objects=objects,
        message=message,
        magnitude=magnitude,
        hard=kind != "constraint",
        severity=_SEVERITY[kind],
        suggestion=_suggestion(kind, objects),
    )


class ConstraintResult(BaseModel):
    constraint: str
    satisfied: bool
    detail: str


class VerificationReport(BaseModel):
    violations: list[Violation] = Field(default_factory=list)
    constraint_results: list[ConstraintResult] = Field(default_factory=list)
    metrics: dict[str, float] = Field(default_factory=dict)
    score: float = 0.0
    passed: bool = False

    def violating_objects(self) -> list[str]:
        seen: list[str] = []
        for v in self.violations:
            for oid in v.objects:
                if oid not in seen:
                    seen.append(oid)
        return seen


# -- hard geometric checks ------------------------------------------------------------


def check_unplaced(memory: SpatialMemory) -> list[Violation]:
    return [_violation("unplaced", [oid], f"{oid} could not be placed") for oid in memory.unplaced]


def check_collisions(memory: SpatialMemory) -> list[Violation]:
    """3D box overlap: footprints intersect *and* height ranges intersect.

    The height test is what lets a lamp rest on a nightstand without counting as a collision.
    """
    objs = list(memory.objects.values())
    out: list[Violation] = []
    for i, a in enumerate(objs):
        for b in objs[i + 1 :]:
            if not vertical_overlap(a, b):
                continue
            area = footprint(a).overlap_area(footprint(b))
            if area > 0:
                out.append(
                    _violation(
                        "collision",
                        [a.id, b.id],
                        f"{a.id} overlaps {b.id} by {area:.2f} m^2",
                        area,
                    )
                )
    return out


def check_bounds(memory: SpatialMemory) -> list[Violation]:
    room = room_box(memory.room)
    out: list[Violation] = []
    for obj in memory.objects.values():
        box = footprint(obj)
        excess = max(
            room.min_x - box.min_x,
            room.min_y - box.min_y,
            box.max_x - room.max_x,
            box.max_y - room.max_y,
            obj.top - memory.room.height,
            0.0,
        )
        if excess > EPS:
            out.append(
                _violation(
                    "out_of_bounds",
                    [obj.id],
                    f"{obj.id} extends {excess:.2f} m outside the room",
                    excess,
                )
            )
    return out


def check_support(memory: SpatialMemory) -> list[Violation]:
    """Objects that should rest on another object actually do; nothing else floats."""
    out: list[Violation] = []
    for obj in memory.objects.values():
        entry = CATALOG.get(obj.category)
        needs_support = bool(entry and entry.is_supported) or obj.supported_by is not None
        if not needs_support:
            if obj.elevation > SUPPORT_TOLERANCE:
                out.append(
                    _violation(
                        "unsupported",
                        [obj.id],
                        f"{obj.id} floats {obj.elevation:.2f} m above the floor",
                        obj.elevation,
                    )
                )
            continue
        supporter = memory.objects.get(obj.supported_by or "")
        problem: str | None = None
        if supporter is None:
            problem = "has no supporting object"
        elif entry is not None and supporter.category not in entry.supported_on:
            problem = f"cannot rest on a {supporter.category}"
        elif not contains(footprint(supporter), footprint(obj)):
            problem = f"overhangs the edge of {supporter.id}"
        elif abs(obj.elevation - supporter.top) > SUPPORT_TOLERANCE:
            problem = f"is not resting on the top surface of {supporter.id}"
        if problem:
            involved = [obj.id] + ([supporter.id] if supporter is not None else [])
            out.append(_violation("unsupported", involved, f"{obj.id} {problem}"))
    return out


def check_openings(memory: SpatialMemory) -> list[Violation]:
    out: list[Violation] = []
    for opening in memory.room.openings:
        if opening.kind == OpeningKind.DOOR:
            zone = door_swing_zone(memory.room, opening)
            for obj in memory.objects.values():
                area = footprint(obj).overlap_area(zone)
                if area > 0:
                    out.append(
                        _violation(
                            "blocks_door",
                            [obj.id],
                            f"{obj.id} blocks the {opening.wall.value} door",
                            area,
                        )
                    )
        else:
            seg = opening_segment(memory.room, opening)
            for obj in memory.objects.values():
                if obj.supported_by is not None:
                    continue  # small items standing on furniture never block a window
                if obj.height > WINDOW_SILL_HEIGHT and footprint(obj).gap(seg) <= WALL_TOLERANCE:
                    out.append(
                        _violation(
                            "blocks_window",
                            [obj.id],
                            f"{obj.id} ({obj.height:.1f} m) blocks the {opening.wall.value} window",
                        )
                    )
    return out


def required_clearance(memory: SpatialMemory, obj: PlacedObject) -> float:
    entry = CATALOG.get(obj.category)
    required = entry.front_clearance if entry else 0.0
    for c in memory.constraints:
        if (
            c.type == ConstraintType.CLEARANCE
            and c.subject in (obj.id, obj.category)
            and c.distance is not None
        ):
            required = max(required, c.distance)
    return required


def check_clearance(memory: SpatialMemory) -> list[Violation]:
    out: list[Violation] = []
    for obj in memory.objects.values():
        clearance = required_clearance(memory, obj)
        if clearance <= 0:
            continue
        zone = front_zone(obj, clearance)
        exempt = FRONT_ZONE_EXEMPT.get(obj.category, frozenset())
        for other in memory.objects.values():
            if other.id == obj.id or other.category in exempt or other.supported_by is not None:
                continue
            area = footprint(other).overlap_area(zone)
            if area > 0:
                out.append(
                    _violation(
                        "clearance",
                        [obj.id, other.id],
                        f"{other.id} intrudes into the {clearance:.1f} m clearance "
                        f"in front of {obj.id}",
                        area,
                    )
                )
    return out


# -- relations ------------------------------------------------------------------------


@dataclass(frozen=True)
class Frame:
    """A relation target: a footprint plus the direction its front faces.

    Furniture faces along its front vector; an opening "faces" into the room.
    """

    id: str
    box: Box
    front: tuple[int, int]


def target_frames(memory: SpatialMemory, ref: str) -> list[Frame]:
    placed = memory.resolve(ref)
    if placed:
        return [Frame(o.id, footprint(o), front_vector(o.rotation)) for o in placed]
    return [
        Frame(
            f"{op.kind.value}@{op.wall.value}",
            opening_segment(memory.room, op),
            INWARD_NORMAL[op.wall],
        )
        for op in memory.room.openings
        if op.kind.value == ref
    ]


def resolve_targets(memory: SpatialMemory, ref: str) -> list[tuple[str, Box]]:
    return [(f.id, f.box) for f in target_frames(memory, ref)]


def _interval(box: Box, axis: int) -> tuple[float, float]:
    return (box.min_x, box.max_x) if axis == 0 else (box.min_y, box.max_y)


def _interval_overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Overlap length of two intervals; negative values are the gap between them."""
    return min(a[1], b[1]) - max(a[0], b[0])


def relation_penalty(
    ctype: ConstraintType, subject: PlacedObject, target: Frame, limit: float | None = None
) -> float:
    """How far ``subject`` is from satisfying a BESIDE / OPPOSITE / FACING relation.

    Returns 0.0 when the relation holds, a positive distance-like penalty otherwise. Used both
    by the verifier (holds?) and the planner (how close is this candidate?).
    """
    sbox = footprint(subject)
    sx, sy = sbox.center
    tx, ty = target.box.center
    front_axis = 0 if target.front[0] != 0 else 1
    side_axis = 1 - front_axis

    if ctype == ConstraintType.BESIDE:
        gap = sbox.gap(target.box)
        excess_gap = max(gap - (limit or BESIDE_DEFAULT), 0.0)
        band = _interval(target.box, front_axis)
        if band[1] - band[0] <= EPS:  # a door/window has no depth: "beside" means close to it
            return excess_gap
        # The subject must lie alongside the target over its whole depth (a nightstand next to
        # the bed, not level with the foot of the bed) and must not overlap it sideways.
        extent = _interval(sbox, front_axis)
        outside_band = max(band[0] - extent[0], extent[1] - band[1], 0.0)
        side_overlap = max(
            _interval_overlap(_interval(sbox, side_axis), _interval(target.box, side_axis)), 0.0
        )
        return excess_gap + outside_band + side_overlap

    if ctype == ConstraintType.OPPOSITE:
        fs = front_vector(subject.rotation)
        penalty = 0.0 if fs == (-target.front[0], -target.front[1]) else 1.0
        ahead = (sx - tx) * target.front[0] + (sy - ty) * target.front[1]
        if ahead <= EPS:
            penalty += 1.0 + abs(ahead)
        lateral = _interval_overlap(_interval(sbox, side_axis), _interval(target.box, side_axis))
        if lateral <= EPS:
            penalty += abs(lateral) + 0.1
        return penalty

    if ctype == ConstraintType.FACING:
        dx, dy = tx - sx, ty - sy
        norm = math.hypot(dx, dy)
        if norm < EPS:
            return 2.0
        fx, fy = front_vector(subject.rotation)
        cos = (fx * dx + fy * dy) / norm
        return 0.0 if cos >= FACING_COS - EPS else 1.0 - cos

    raise ValueError(f"{ctype.value} is not a frame relation")


FRAME_RELATIONS = frozenset({ConstraintType.BESIDE, ConstraintType.OPPOSITE, ConstraintType.FACING})


# -- constraint evaluation ------------------------------------------------------------


def evaluate_constraint(memory: SpatialMemory, c: Constraint) -> ConstraintResult:
    desc = c.describe()
    subjects = memory.resolve(c.subject)
    if not subjects:
        return ConstraintResult(constraint=desc, satisfied=False, detail="subject not placed")

    if c.type == ConstraintType.CLEARANCE:
        bad = [
            v
            for v in check_clearance(memory)
            if v.objects[0] in {s.id for s in subjects}
        ]  # fmt: skip
        return ConstraintResult(
            constraint=desc,
            satisfied=not bad,
            detail="clear" if not bad else bad[0].message,
        )

    if c.type == ConstraintType.AGAINST_WALL:
        walls = [c.wall] if c.wall else list(Wall)
        for s in subjects:
            best = min(wall_gap(s, w, memory.room) for w in walls)
            if best > WALL_TOLERANCE:
                return ConstraintResult(
                    constraint=desc,
                    satisfied=False,
                    detail=f"{s.id} is {best:.2f} m from the wall",
                )
        return ConstraintResult(constraint=desc, satisfied=True, detail="against wall")

    if c.type == ConstraintType.ON:
        target_ids = {o.id for o in memory.resolve(c.target or "")}
        unsupported = {v.objects[0] for v in check_support(memory)}
        for s in subjects:
            if s.supported_by not in target_ids or s.id in unsupported:
                where = s.supported_by or "the floor"
                return ConstraintResult(
                    constraint=desc, satisfied=False, detail=f"{s.id} rests on {where}"
                )
        return ConstraintResult(constraint=desc, satisfied=True, detail="supported")

    frames = target_frames(memory, c.target or "")
    if not frames:
        return ConstraintResult(constraint=desc, satisfied=False, detail="target not found")

    if c.type in FRAME_RELATIONS:
        for s in subjects:
            candidates = [f for f in frames if f.id != s.id]
            if not any(relation_penalty(c.type, s, f, c.distance) <= EPS for f in candidates):
                rel = c.type.value.lower().replace("_", " ")
                return ConstraintResult(
                    constraint=desc,
                    satisfied=False,
                    detail=f"{s.id} is not {rel} {c.target}",
                )
        return ConstraintResult(constraint=desc, satisfied=True, detail="satisfied")

    for s in subjects:
        box = footprint(s)
        nearest = min(
            (f.box.gap(box) for f in frames if f.id != s.id), default=float("inf")
        )  # fmt: skip
        if c.type == ConstraintType.NEAR:
            limit = c.distance or NEAR_DEFAULT
            if nearest > limit:
                return ConstraintResult(
                    constraint=desc,
                    satisfied=False,
                    detail=f"{s.id} is {nearest:.2f} m away (max {limit:.2f} m)",
                )
        else:
            limit = c.distance or AWAY_DEFAULT
            if nearest < limit:
                return ConstraintResult(
                    constraint=desc,
                    satisfied=False,
                    detail=f"{s.id} is only {nearest:.2f} m away (min {limit:.2f} m)",
                )
    return ConstraintResult(constraint=desc, satisfied=True, detail="satisfied")


def _constraint_violations(
    memory: SpatialMemory, results: list[ConstraintResult]
) -> list[Violation]:
    out: list[Violation] = []
    for c, res in zip(memory.constraints, results, strict=True):
        if res.satisfied or c.type == ConstraintType.CLEARANCE:
            continue  # clearance failures are already reported as clearance violations
        involved = [o.id for o in memory.resolve(c.subject)]
        if c.target:
            involved += [o.id for o in memory.resolve(c.target)]
        out.append(_violation("constraint", involved, f"{res.constraint} violated: {res.detail}"))
    return out


# -- aggregate ------------------------------------------------------------------------


def hard_violations(memory: SpatialMemory) -> list[Violation]:
    """Every hard geometric rule (used by the planner's feasibility filter)."""
    return (
        check_bounds(memory)
        + check_collisions(memory)
        + check_openings(memory)
        + check_clearance(memory)
        + check_support(memory)
    )


def verify(memory: SpatialMemory) -> VerificationReport:
    collisions = check_collisions(memory)
    bounds = check_bounds(memory)
    support = check_support(memory)
    openings = check_openings(memory)
    clearance = check_clearance(memory)
    unplaced = check_unplaced(memory)
    results = [evaluate_constraint(memory, c) for c in memory.constraints]
    soft = _constraint_violations(memory, results)

    hard = unplaced + collisions + bounds + support + openings + clearance
    satisfied = sum(1 for r in results if r.satisfied)
    ratio = satisfied / len(results) if results else 1.0
    score = ratio * max(0.0, 1.0 - 0.15 * len(hard))
    metrics = {
        "objects_placed": float(len(memory.objects)),
        "collisions": float(len(collisions)),
        "boundary_violations": float(len(bounds)),
        "support_violations": float(len(support)),
        "opening_blocks": float(len(openings)),
        "clearance_violations": float(len(clearance)),
        "unplaced": float(len(unplaced)),
        "constraints_total": float(len(results)),
        "constraints_satisfied": float(satisfied),
        "constraint_satisfaction": ratio,
    }
    return VerificationReport(
        violations=hard + soft,
        constraint_results=results,
        metrics=metrics,
        score=round(score, 4),
        passed=not hard and satisfied == len(results),
    )
