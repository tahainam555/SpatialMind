"""Spatial Planning agent (Agent 2): deterministic, constraint-aware layout planning.

The LLM never produces coordinates. Instead the planner enumerates candidate poses
(wall-snapped for wall furniture, a grid for free-standing items, the top surface of a
supporter for small items such as lamps), discards any that violate hard geometric rules
(collision, bounds, support, doors, windows, clearance) and scores the rest by how well they
satisfy the user's constraints. Planning state lives in ``SpatialMemory`` so a refinement pass
can repair only the objects that verification flagged.
"""

from __future__ import annotations

import math
from collections.abc import Iterator

from spatialmind.catalog import CATALOG, CatalogEntry
from spatialmind.geometry.boxes import (
    EPS,
    WALL_ROTATION,
    Box,
    footprint,
    front_vector,
    wall_gap,
)
from spatialmind.geometry.verifier import (
    AWAY_DEFAULT,
    FRAME_RELATIONS,
    NEAR_DEFAULT,
    WALL_TOLERANCE,
    Frame,
    VerificationReport,
    hard_violations,
    relation_penalty,
    resolve_targets,
    target_frames,
    verify,
)
from spatialmind.memory import Pose, SpatialMemory
from spatialmind.schemas import Constraint, ConstraintType, PlacedObject, SceneSpec, Wall

GRID_STEP = 0.25  # metres between candidate positions
MULTI_START = 10  # number of anchor poses tried by plan()
MIN_START_SPACING = 0.5  # metres: minimum spacing between anchor poses with the same rotation
_COMPANIONS = frozenset({"chair", "nightstand", "coffee_table"})  # placed after their anchors

# Default design rules added when the user does not specify them.
_DEFAULT_NEAR: dict[str, tuple[str, float]] = {
    "nightstand": ("bed", 0.6),
    "chair": ("desk", 0.3),
    "coffee_table": ("sofa", 0.9),
}
_DEFAULT_AWAY: dict[str, tuple[str, float]] = {"tv_stand": ("sofa", 2.0)}

# Objects that should face a partner object (front vector pointing at the partner).
_FACING: dict[str, tuple[str, ...]] = {
    "chair": ("desk",),
    "tv_stand": ("sofa",),
    "armchair": ("tv_stand",),
}
# Placed first (in this order) so that dependent objects can be positioned relative to them.
_ANCHORS = ("bed", "sofa", "tv_stand")


def instance_ids(spec: SceneSpec) -> list[tuple[str, str]]:
    """Expand object requests into unique (id, category) instances: bed_1, chair_1, chair_2..."""
    counts: dict[str, int] = {}
    out: list[tuple[str, str]] = []
    for req in spec.objects:
        for _ in range(req.quantity):
            counts[req.category] = counts.get(req.category, 0) + 1
            out.append((f"{req.category}_{counts[req.category]}", req.category))
    return out


def with_defaults(spec: SceneSpec) -> list[Constraint]:
    """User constraints plus default design rules for categories that are present."""
    present = {o.category for o in spec.objects}
    constraints = list(spec.constraints)
    has_wall = {c.subject for c in constraints if c.type == ConstraintType.AGAINST_WALL}
    has_near = {c.subject for c in constraints if c.type == ConstraintType.NEAR}
    has_away = {c.subject for c in constraints if c.type == ConstraintType.AWAY_FROM}
    has_on = {c.subject for c in constraints if c.type == ConstraintType.ON}
    for category in sorted(present):
        entry = CATALOG[category]
        if not entry.freestanding and category not in has_wall:
            constraints.append(Constraint(type=ConstraintType.AGAINST_WALL, subject=category))
        if entry.is_supported and category not in has_on:
            supporter = next((s for s in entry.supported_on if s in present), None)
            if supporter:
                constraints.append(
                    Constraint(type=ConstraintType.ON, subject=category, target=supporter)
                )
        near = _DEFAULT_NEAR.get(category)
        if near and near[0] in present and category not in has_near:
            constraints.append(
                Constraint(
                    type=ConstraintType.NEAR, subject=category, target=near[0], distance=near[1]
                )
            )
        away = _DEFAULT_AWAY.get(category)
        if away and away[0] in present and category not in has_away:
            constraints.append(
                Constraint(
                    type=ConstraintType.AWAY_FROM,
                    subject=category,
                    target=away[0],
                    distance=away[1],
                )
            )
    return constraints


def new_memory(spec: SceneSpec) -> SpatialMemory:
    memory = SpatialMemory(room=spec.resolved_room, constraints=with_defaults(spec))
    memory.unplaced = [oid for oid, _ in instance_ids(spec)]
    memory.log("init", f"{len(memory.unplaced)} objects to place, {len(memory.constraints)} rules")
    return memory


def _group(category: str) -> int:
    """Placement group: anchors, their companions, other furniture, other companions.

    Companions of an anchor (nightstands of the bed, the coffee table of the sofa) are placed
    straight after the anchors so that other furniture cannot take the spots beside them; a
    companion of ordinary furniture (the desk chair) waits until that furniture is placed.
    """
    if category in _ANCHORS:
        return 0
    if category in _COMPANIONS:
        partner = _DEFAULT_NEAR.get(category, ("", 0.0))[0]
        return 1 if partner in _ANCHORS else 3
    return 2


def _order(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    def key(item: tuple[str, str]) -> tuple[bool, int, int, float, str]:
        entry = CATALOG[item[1]]
        rank = _ANCHORS.index(item[1]) if item[1] in _ANCHORS else len(_ANCHORS)
        return (
            entry.is_supported,  # items resting on furniture go after their supporters
            _group(item[1]),
            rank,
            -entry.width * entry.depth,
            item[0],
        )

    return sorted(items, key=key)


# -- candidate generation -------------------------------------------------------------


def _steps(lo: float, hi: float) -> Iterator[float]:
    if hi < lo:
        return
    n = int(math.floor((hi - lo) / GRID_STEP + 1e-9))
    for i in range(n + 1):
        yield round(lo + i * GRID_STEP, 4)
    if (hi - lo) - n * GRID_STEP > 1e-6:
        yield round(hi, 4)


def candidate_poses(memory: SpatialMemory, entry: CatalogEntry) -> Iterator[Pose]:
    room = memory.room
    if entry.freestanding:
        for rot in (0, 90, 180, 270):
            w, d = (entry.depth, entry.width) if rot in (90, 270) else (entry.width, entry.depth)
            for x in _steps(w / 2, room.width - w / 2):
                for y in _steps(d / 2, room.depth - d / 2):
                    yield (x, y, rot)
        return
    floor = [footprint(o) for o in memory.objects.values() if o.supported_by is None]
    for wall in (Wall.NORTH, Wall.WEST, Wall.EAST, Wall.SOUTH):
        rot = WALL_ROTATION[wall]
        w, d = (entry.depth, entry.width) if rot in (90, 270) else (entry.width, entry.depth)
        horizontal = wall in (Wall.NORTH, Wall.SOUTH)
        along = w if horizontal else d
        length = room.width if horizontal else room.depth
        lo, hi = along / 2, length - along / 2
        positions = list(_steps(lo, hi))
        # Contact positions: flush against each placed neighbour, so items such as nightstands
        # can sit right beside the bed instead of wherever the 0.25 m grid happens to fall.
        for box in floor:
            edges = (box.min_x, box.max_x) if horizontal else (box.min_y, box.max_y)
            for p in (round(edges[0] - along / 2, 4), round(edges[1] + along / 2, 4)):
                if lo - 1e-9 <= p <= hi + 1e-9 and all(abs(p - q) > 1e-6 for q in positions):
                    positions.append(p)
        if horizontal:
            y = room.depth - d / 2 if wall == Wall.NORTH else d / 2
            for x in positions:
                yield (x, round(y, 4), rot)
        else:
            x = room.width - w / 2 if wall == Wall.EAST else w / 2
            for y in positions:
                yield (round(x, 4), y, rot)


def supported_candidates(
    memory: SpatialMemory, object_id: str, entry: CatalogEntry
) -> Iterator[PlacedObject]:
    """Poses on top of every placed supporter: the centre first, then the corners."""
    # Snapshot: the caller temporarily inserts candidates into memory.objects while iterating.
    for sup in list(memory.objects.values()):
        if sup.category not in entry.supported_on or sup.id == object_id:
            continue
        box = footprint(sup)
        w, d = (
            (entry.depth, entry.width) if sup.rotation in (90, 270) else (entry.width, entry.depth)
        )
        if w > box.width + EPS or d > box.depth + EPS:
            continue
        cx, cy = box.center
        xs = [cx, box.min_x + w / 2, box.max_x - w / 2]
        ys = [cy, box.min_y + d / 2, box.max_y - d / 2]
        seen: set[tuple[float, float]] = set()
        for x in xs:
            for y in ys:
                key = (round(x, 4), round(y, 4))
                if key in seen:
                    continue
                seen.add(key)
                yield PlacedObject(
                    id=object_id,
                    category=entry.category,
                    width=entry.width,
                    depth=entry.depth,
                    height=entry.height,
                    x=key[0],
                    y=key[1],
                    rotation=sup.rotation,
                    elevation=round(sup.top, 4),
                    supported_by=sup.id,
                )


def _candidates(
    memory: SpatialMemory, object_id: str, entry: CatalogEntry
) -> Iterator[PlacedObject]:
    if entry.is_supported:
        yield from supported_candidates(memory, object_id, entry)
        return
    for x, y, rot in candidate_poses(memory, entry):
        yield PlacedObject(
            id=object_id,
            category=entry.category,
            width=entry.width,
            depth=entry.depth,
            height=entry.height,
            x=x,
            y=y,
            rotation=rot,
        )


# -- feasibility and scoring ----------------------------------------------------------


def _feasible(memory: SpatialMemory, obj: PlacedObject) -> bool:
    """Hard geometric rules, evaluated with the candidate temporarily inserted."""
    memory.objects[obj.id] = obj
    try:
        return not hard_violations(memory)
    finally:
        del memory.objects[obj.id]


def _gap_to(box: Box, targets: list[tuple[str, Box]], self_id: str) -> float | None:
    gaps = [box.gap(tbox) for tid, tbox in targets if tid != self_id]
    return min(gaps) if gaps else None


def _relation_score(penalty: float) -> float:
    return 3.0 if penalty <= EPS else -penalty - 0.5


def _frame_relation_score(memory: SpatialMemory, obj: PlacedObject, c: Constraint) -> float | None:
    """Score a BESIDE / OPPOSITE / FACING constraint for a candidate (None = not applicable)."""
    if c.subject in (obj.id, obj.category):
        frames = [f for f in target_frames(memory, c.target or "") if f.id != obj.id]
        if not frames:
            return None
        return _relation_score(min(relation_penalty(c.type, obj, f, c.distance) for f in frames))
    if c.target in (obj.id, obj.category):
        subjects = [s for s in memory.resolve(c.subject) if s.id != obj.id]
        if not subjects:
            return None
        frame = Frame(obj.id, footprint(obj), front_vector(obj.rotation))
        scores = [_relation_score(relation_penalty(c.type, s, frame, c.distance)) for s in subjects]
        return sum(scores) / len(scores)
    return None


SYMMETRY_BONUS = 0.5


def _symmetry_score(memory: SpatialMemory, obj: PlacedObject) -> float:
    """Soft preference for symmetry / balance (proposal §5): siblings related to the same
    target, e.g. two nightstands beside one bed, are spread over both sides of it."""
    siblings = [o for o in memory.objects.values() if o.category == obj.category and o.id != obj.id]
    if not siblings:
        return 0.0
    for c in memory.constraints:
        if c.subject not in (obj.id, obj.category) or not c.target:
            continue
        if c.type not in (ConstraintType.BESIDE, ConstraintType.NEAR):
            continue
        targets = [o for o in memory.resolve(c.target) if o.supported_by is None]
        if len(targets) != 1:
            continue
        mine = _side_of(obj, targets[0])
        same = sum(1 for s in siblings if _side_of(s, targets[0]) == mine)
        return SYMMETRY_BONUS if same * 2 < len(siblings) + 1 else -SYMMETRY_BONUS
    return 0.0


def _side_of(obj: PlacedObject, target: PlacedObject) -> bool:
    """Which side of the target (along its left/right axis) the object is on."""
    fx, fy = front_vector(target.rotation)
    return (obj.x - target.x) * -fy + (obj.y - target.y) * fx >= 0


def _score(memory: SpatialMemory, obj: PlacedObject) -> float:
    box = footprint(obj)
    score = _symmetry_score(memory, obj)
    for c in memory.constraints:
        is_subject = c.subject in (obj.id, obj.category)
        is_target = c.target is not None and c.target in (obj.id, obj.category)
        if c.type == ConstraintType.AGAINST_WALL and is_subject:
            walls = [c.wall] if c.wall else list(Wall)
            wall_dist = min(wall_gap(obj, w, memory.room) for w in walls)
            score += 2.0 if wall_dist <= WALL_TOLERANCE else -wall_dist
        elif c.type == ConstraintType.ON and is_subject:
            target_ids = {o.id for o in memory.resolve(c.target or "")}
            score += 3.0 if obj.supported_by in target_ids else -1.0
        elif c.type in FRAME_RELATIONS:
            rel = _frame_relation_score(memory, obj, c)
            if rel is not None:
                score += rel
        elif c.type in (ConstraintType.NEAR, ConstraintType.AWAY_FROM) and (
            is_subject or is_target
        ):
            partner_ref = c.target if is_subject else c.subject
            assert partner_ref is not None
            partner_gap = _gap_to(box, resolve_targets(memory, partner_ref), obj.id)
            if partner_gap is None:
                continue  # partner not placed yet; it will be scored when it is placed
            gap = partner_gap
            if c.type == ConstraintType.NEAR:
                limit = c.distance or NEAR_DEFAULT
                score += (3.0 + (1 - gap / limit) * 0.5) if gap <= limit else -(gap - limit)
            else:
                limit = c.distance or AWAY_DEFAULT
                score += (3.0 + min(gap, 2 * limit) * 0.1) if gap >= limit else -(limit - gap) * 2
    for partner_category in _FACING.get(obj.category, ()):
        partners = memory.resolve(partner_category)
        if partners:  # face the partner: front vector aligned with the direction towards it
            dx, dy = partners[0].x - obj.x, partners[0].y - obj.y
            norm = math.hypot(dx, dy) or 1.0
            fx, fy = front_vector(obj.rotation)
            score += 2.0 * (fx * dx + fy * dy) / norm
            break
    return score


def ranked_poses(
    memory: SpatialMemory, object_id: str, category: str
) -> list[tuple[float, PlacedObject]]:
    """All feasible, non-rejected poses for an object, best first (stable order on ties)."""
    entry = CATALOG[category]
    scored: list[tuple[float, PlacedObject]] = []
    for obj in _candidates(memory, object_id, entry):
        if memory.is_rejected(object_id, (obj.x, obj.y, obj.rotation)):
            continue
        if _feasible(memory, obj):
            scored.append((_score(memory, obj), obj))
    scored.sort(key=lambda item: -item[0])  # sort is stable, so ties keep generation order
    return scored


def place_object(memory: SpatialMemory, object_id: str, category: str) -> bool:
    """Place a single object at its best feasible pose. Returns False if none exists."""
    ranked = ranked_poses(memory, object_id, category)
    if not ranked:
        if object_id not in memory.unplaced:
            memory.unplaced.append(object_id)
        memory.log("fail", f"no feasible pose for {object_id}")
        return False
    memory.place(ranked[0][1])
    return True


def _diverse(ranked: list[tuple[float, PlacedObject]], count: int) -> list[PlacedObject]:
    """Pick up to ``count`` high-scoring poses that are spread out (not 0.25 m neighbours)."""
    chosen: list[PlacedObject] = []
    for _, obj in ranked:
        if all(
            o.rotation != obj.rotation or math.hypot(o.x - obj.x, o.y - obj.y) >= MIN_START_SPACING
            for o in chosen
        ):
            chosen.append(obj)
            if len(chosen) == count:
                break
    return chosen


def plan(spec: SceneSpec, starts: int = MULTI_START) -> SpatialMemory:
    """Initial planning pass: place every requested object.

    Greedy placement can paint itself into a corner (e.g. a bed pushed into a corner leaves no
    room for two nightstands), so the anchor object is tried at several spread-out poses and the
    best complete layout (by verifier score) wins. Fully deterministic.
    """
    base = new_memory(spec)
    order = _order(instance_ids(spec))
    first_id, first_category = order[0]
    starts_poses: list[PlacedObject | None] = list(
        _diverse(ranked_poses(base, first_id, first_category), starts)
    ) or [None]

    best: tuple[tuple[bool, float, int], SpatialMemory] | None = None
    for start in starts_poses:
        memory = base.model_copy(deep=True)
        if start is not None:
            memory.place(start)
        for object_id, category in order[1:] if start is not None else order:
            place_object(memory, object_id, category)
        report = verify(memory)
        key = (report.passed, report.score, -len(memory.unplaced))
        if best is None or key > best[0]:
            best = (key, memory)
        if report.passed and report.score >= 1.0:
            break
    assert best is not None
    memory = best[1]
    memory.log("plan", f"placed {len(memory.objects)}, unplaced {len(memory.unplaced)}")
    return memory


def baseline_plan(spec: SceneSpec) -> SpatialMemory:
    """Single-pass baseline *without* spatial memory (proposal §9 sanity check).

    Each object is placed at its best pose considering only the empty room and its own
    constraints; it never sees the other objects, there is no verification and no refinement.
    Comparing it with ``plan`` + the refinement loop shows what spatial memory contributes.
    """
    memory = new_memory(spec)
    for object_id, category in _order(instance_ids(spec)):
        scratch = SpatialMemory(room=memory.room, constraints=memory.constraints)
        ranked = ranked_poses(scratch, object_id, category)
        if ranked:
            memory.place(ranked[0][1])
        else:
            memory.log("fail", f"no feasible pose for {object_id}")
    memory.log("plan", f"baseline placed {len(memory.objects)}, unplaced {len(memory.unplaced)}")
    return memory


MINIMAL_REPAIR_ITERATIONS = 1  # replan passes that only move the least important object


def repair_set(memory: SpatialMemory, report: VerificationReport, minimal: bool) -> list[str]:
    """Objects to lift for a repair pass.

    A minimal repair moves, for every violation, only the lowest-priority object involved (the
    nightstand rather than the bed it collides with), so good anchor poses survive. A full
    repair moves every object named in any violation.
    """
    if not minimal:
        return report.violating_objects()
    known = [(oid, o.category) for oid, o in memory.objects.items()]
    known += [(oid, oid.rsplit("_", 1)[0]) for oid in memory.unplaced]
    rank = {oid: i for i, (oid, _) in enumerate(_order(known))}
    chosen: list[str] = []
    for v in report.violations:
        involved = [oid for oid in v.objects if oid in rank]
        if involved:
            culprit = max(involved, key=lambda oid: rank[oid])
            if culprit not in chosen:
                chosen.append(culprit)
    return chosen


def replan(memory: SpatialMemory, report: VerificationReport) -> SpatialMemory:
    """Repair a layout using structured verifier feedback.

    Objects selected by ``repair_set`` are lifted out (their old pose is remembered as rejected,
    so it is never chosen again) and re-placed. The first pass is a minimal repair; later passes
    escalate to moving every flagged object. Objects resting on a lifted object move with it.
    Everything else stays where it was.
    """
    memory.iteration += 1
    minimal = memory.iteration <= MINIMAL_REPAIR_ITERATIONS
    flagged = repair_set(memory, report, minimal)
    mode = "minimal" if minimal else "full"
    memory.log("replan", f"{mode} repair of {', '.join(flagged) if flagged else 'nothing'}")
    items: list[tuple[str, str]] = []
    for object_id in flagged:
        obj = memory.objects.get(object_id)
        if obj is not None:
            memory.remove(object_id, reject_pose=True)
            items.append((object_id, obj.category))
        elif object_id in memory.unplaced:
            items.append((object_id, object_id.rsplit("_", 1)[0]))
    lifted = {oid for oid, _ in items}
    for obj in list(memory.objects.values()):
        if obj.supported_by in lifted:
            memory.remove(obj.id, reject_pose=False)
            items.append((obj.id, obj.category))
    for object_id, category in _order(items):
        place_object(memory, object_id, category)
    return memory
