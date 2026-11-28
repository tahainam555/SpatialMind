"""Iteration 2: BESIDE / OPPOSITE / FACING / ON relations, support checks, minimal repair."""

import pytest

from spatialmind.agents.llm import MockProvider
from spatialmind.agents.planner import baseline_plan, plan, repair_set, replan
from spatialmind.agents.understanding import UnderstandingAgent
from spatialmind.catalog import normalize_category
from spatialmind.controller.pipeline import Pipeline, inject_fault
from spatialmind.geometry.verifier import (
    check_collisions,
    check_openings,
    check_support,
    evaluate_constraint,
    verify,
)
from spatialmind.memory import SpatialMemory
from spatialmind.schemas import (
    Constraint,
    ConstraintType,
    ObjectRequest,
    Opening,
    OpeningKind,
    PlacedObject,
    Room,
    SceneSpec,
    Wall,
)

PROPOSAL = (
    "A modern bedroom with a double bed against the north wall, two nightstands beside the "
    "bed, a wardrobe opposite the bed, and a study desk near the window."
)


def obj(
    oid: str,
    cat: str,
    w: float,
    d: float,
    h: float,
    x: float,
    y: float,
    rot: int = 0,
    elevation: float = 0.0,
    supported_by: str | None = None,
) -> PlacedObject:
    return PlacedObject(
        id=oid,
        category=cat,
        width=w,
        depth=d,
        height=h,
        x=x,
        y=y,
        rotation=rot,
        elevation=elevation,
        supported_by=supported_by,
    )


def bed() -> PlacedObject:
    return obj("bed_1", "bed", 1.6, 2.0, 0.6, 2.0, 3.0)  # against north wall of a 4x4 room


def memory_with(
    *objects: PlacedObject, constraints: list[Constraint] | None = None, room: Room | None = None
) -> SpatialMemory:
    m = SpatialMemory(room=room or Room(width=4, depth=4), constraints=constraints or [])
    for o in objects:
        m.objects[o.id] = o
    return m


def holds(memory: SpatialMemory, ctype: ConstraintType, subject: str, target: str) -> bool:
    c = Constraint(type=ctype, subject=subject, target=target)
    return evaluate_constraint(memory, c).satisfied


# -- relation predicates --------------------------------------------------------------


def test_beside_requires_side_by_side_not_in_front() -> None:
    beside = obj("nightstand_1", "nightstand", 0.45, 0.4, 0.55, 0.95, 3.8)
    assert holds(memory_with(bed(), beside), ConstraintType.BESIDE, "nightstand", "bed")
    in_front = obj("nightstand_1", "nightstand", 0.45, 0.4, 0.55, 2.0, 1.7)
    assert not holds(memory_with(bed(), in_front), ConstraintType.BESIDE, "nightstand", "bed")
    far = obj("nightstand_1", "nightstand", 0.45, 0.4, 0.55, 0.25, 3.8)
    assert not holds(memory_with(bed(), far), ConstraintType.BESIDE, "nightstand", "bed")


def test_opposite_requires_facing_fronts_across_the_room() -> None:
    across = obj("wardrobe_1", "wardrobe", 1.2, 0.6, 2.0, 2.0, 0.3, rot=180)
    assert holds(memory_with(bed(), across), ConstraintType.OPPOSITE, "wardrobe", "bed")
    same_wall = obj("wardrobe_1", "wardrobe", 1.2, 0.6, 2.0, 3.4, 3.7, rot=0)
    assert not holds(memory_with(bed(), same_wall), ConstraintType.OPPOSITE, "wardrobe", "bed")
    offset = obj("wardrobe_1", "wardrobe", 1.2, 0.6, 2.0, 3.6, 0.3, rot=180)  # no overlap in x
    assert not holds(memory_with(bed(), offset), ConstraintType.OPPOSITE, "wardrobe", "bed")


def test_facing_checks_front_direction() -> None:
    tv = obj("tv_stand_1", "tv_stand", 1.2, 0.4, 0.5, 2.0, 0.2, rot=180)
    sofa_facing = obj("sofa_1", "sofa", 2.0, 0.9, 0.85, 2.0, 3.55, rot=0)
    assert holds(memory_with(tv, sofa_facing), ConstraintType.FACING, "sofa", "tv_stand")
    sofa_away = obj("sofa_1", "sofa", 2.0, 0.9, 0.85, 2.0, 3.55, rot=180)
    assert not holds(memory_with(tv, sofa_away), ConstraintType.FACING, "sofa", "tv_stand")


def test_relations_against_openings_and_missing_targets() -> None:
    room = Room(
        width=4,
        depth=4,
        openings=[Opening(kind=OpeningKind.WINDOW, wall=Wall.NORTH, offset=2.0, width=1.4)],
    )
    desk = obj("desk_1", "desk", 1.2, 0.6, 0.75, 2.0, 1.0, rot=180)  # faces north / window
    m = memory_with(desk, room=room)
    assert holds(m, ConstraintType.FACING, "desk", "window")
    assert not holds(m, ConstraintType.BESIDE, "desk", "door")  # no door in the room
    assert not holds(m, ConstraintType.OPPOSITE, "chair", "desk")  # subject not placed


def test_new_constraint_types_need_a_target_and_describe() -> None:
    with pytest.raises(ValueError):
        Constraint(type=ConstraintType.BESIDE, subject="nightstand")
    c = Constraint(type=ConstraintType.ON, subject="table_lamp", target="desk")
    assert c.describe() == "ON(table_lamp, desk)"


# -- support ---------------------------------------------------------------------------


def nightstand() -> PlacedObject:
    return obj("nightstand_1", "nightstand", 0.45, 0.4, 0.55, 0.95, 3.8)


def lamp(**kw: object) -> PlacedObject:
    args: dict[str, object] = {
        "x": 0.95,
        "y": 3.8,
        "elevation": 0.55,
        "supported_by": "nightstand_1",
    }
    args.update(kw)
    return obj("table_lamp_1", "table_lamp", 0.3, 0.3, 0.5, **args)  # type: ignore[arg-type]


def test_lamp_on_nightstand_is_supported_and_not_a_collision() -> None:
    m = memory_with(nightstand(), lamp())
    assert not check_support(m) and not check_collisions(m)
    assert holds(m, ConstraintType.ON, "table_lamp", "nightstand")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"elevation": 0.8}, "not resting"),
        ({"x": 1.15}, "overhangs"),
        ({"supported_by": "ghost"}, "no supporting"),
    ],
)
def test_support_violations(change: dict[str, object], message: str) -> None:
    m = memory_with(nightstand(), lamp(**change))
    problems = check_support(m)
    assert problems and message in problems[0].message
    assert problems[0].severity == "critical" and problems[0].suggestion


def test_wrong_supporter_and_floating_floor_object() -> None:
    m = memory_with(bed(), lamp(x=2.0, y=3.0, elevation=0.6, supported_by="bed_1"))
    assert "cannot rest on" in check_support(m)[0].message
    floating = memory_with(obj("desk_1", "desk", 1.2, 0.6, 0.75, 2, 2, elevation=0.3))
    assert "floats" in check_support(floating)[0].message


def test_supported_items_do_not_block_windows_and_ceiling_is_a_bound() -> None:
    room = Room(
        width=4,
        depth=4,
        height=2.5,
        openings=[Opening(kind=OpeningKind.WINDOW, wall=Wall.NORTH, offset=2.0, width=1.4)],
    )
    desk = obj("desk_1", "desk", 1.2, 0.6, 0.75, 2.0, 3.7)
    on_desk = lamp(x=2.0, y=3.7, elevation=0.75, supported_by="desk_1")
    assert not check_openings(memory_with(desk, on_desk, room=room))
    tall = memory_with(obj("wardrobe_1", "wardrobe", 1.2, 0.6, 2.0, 2, 2, elevation=0.6), room=room)
    assert verify(tall).metrics["boundary_violations"] == 1


def test_planner_puts_lamps_on_supporters() -> None:
    spec = UnderstandingAgent(MockProvider()).understand(
        "A bedroom with a bed, two nightstands and a lamp on each nightstand."
    )
    assert {o.category: o.quantity for o in spec.objects}["table_lamp"] == 2
    memory = plan(spec)
    lamps = [o for o in memory.objects.values() if o.category == "table_lamp"]
    assert len(lamps) == 2
    assert {lp.supported_by for lp in lamps} == {"nightstand_1", "nightstand_2"}
    assert all(lp.elevation == pytest.approx(0.55) for lp in lamps)
    assert verify(memory).passed


def test_default_on_rule_when_user_gives_none() -> None:
    spec = SceneSpec(objects=[ObjectRequest(category="desk"), ObjectRequest(category="table_lamp")])
    memory = plan(spec)
    assert "ON(table_lamp, desk)" in [c.describe() for c in memory.constraints]
    assert memory.objects["table_lamp_1"].supported_by == "desk_1"


def test_lamp_without_any_supporter_is_unplaced() -> None:
    memory = plan(SceneSpec(objects=[ObjectRequest(category="table_lamp")]))
    assert memory.unplaced == ["table_lamp_1"] and not verify(memory).passed


# -- refinement ------------------------------------------------------------------------


def test_minimal_repair_keeps_the_anchor_pose() -> None:
    pipeline = Pipeline(MockProvider())
    clean = pipeline.run(PROPOSAL)
    repaired = pipeline.run(PROPOSAL, with_fault=True)
    assert repaired.passed and repaired.iterations == 1
    assert repaired.memory["objects"]["bed_1"] == clean.memory["objects"]["bed_1"]


def test_repair_set_minimal_vs_full() -> None:
    memory = plan(UnderstandingAgent(MockProvider()).understand(PROPOSAL))
    inject_fault(memory)
    report = verify(memory)
    full = repair_set(memory, report, minimal=False)
    minimal = repair_set(memory, report, minimal=True)
    assert "bed_1" in full and "bed_1" not in minimal
    assert set(minimal) <= set(full)


def test_replan_moves_items_resting_on_a_lifted_object() -> None:
    spec = SceneSpec(objects=[ObjectRequest(category="desk"), ObjectRequest(category="table_lamp")])
    memory = plan(spec)
    desk = memory.objects["desk_1"]
    memory.objects["desk_1"] = desk.model_copy(update={"x": desk.x + 5})  # out of bounds
    report = verify(memory)
    replan(memory, report)
    assert verify(memory).passed
    assert memory.objects["table_lamp_1"].supported_by == "desk_1"


def test_inject_fault_moves_dependents_and_needs_distinct_poses() -> None:
    memory = plan(
        UnderstandingAgent(MockProvider()).understand(
            "A bedroom with a bed, two nightstands and a lamp on each nightstand."
        )
    )
    assert inject_fault(memory) is not None
    assert verify(memory).metrics["support_violations"] == 0  # lamp moved with its nightstand
    same = memory_with(bed(), bed().model_copy(update={"id": "bed_2"}))
    assert inject_fault(same) is None


def test_baseline_without_memory_collides() -> None:
    spec = UnderstandingAgent(MockProvider()).understand(PROPOSAL)
    report = verify(baseline_plan(spec))
    assert report.metrics["collisions"] > 0 and not report.passed


def test_violations_carry_severity_and_suggestion() -> None:
    m = memory_with(bed(), bed().model_copy(update={"id": "bed_2", "x": 2.2}))
    v = verify(m).violations[0]
    assert v.kind == "collision" and v.severity == "critical"
    assert "bed_1" in v.suggestion and "bed_2" in v.suggestion


# -- Agent 1 parsing -----------------------------------------------------------------


def test_mock_parses_the_full_proposal_sentence() -> None:
    spec = UnderstandingAgent(MockProvider()).understand(PROPOSAL)
    assert spec.room_type.value == "bedroom"  # "study desk" must not make it an office
    assert spec.style == "modern"
    described = {c.describe() for c in spec.constraints}
    assert {
        "AGAINST_WALL(bed, north)",
        "BESIDE(nightstand, bed)",
        "OPPOSITE(wardrobe, bed)",
        "NEAR(desk, window)",
    } <= described


def test_mock_parses_facing_and_irregular_plurals() -> None:
    spec = UnderstandingAgent(MockProvider()).understand(
        "An office with a desk, a chair facing the desk and two bookshelves."
    )
    assert {o.category: o.quantity for o in spec.objects}["bookshelf"] == 2
    assert "FACING(chair, desk)" in [c.describe() for c in spec.constraints]
    assert normalize_category("Bookshelves") == "bookshelf"


def test_on_is_only_for_supported_objects() -> None:
    spec = UnderstandingAgent(MockProvider()).understand("A bedroom with a bed on the rug.")
    assert all(c.type != ConstraintType.ON for c in spec.constraints)


# -- layout quality (contact candidates, symmetry, anchor companions) ----------------


def test_nightstands_flank_the_bed_on_both_sides() -> None:
    memory = plan(UnderstandingAgent(MockProvider()).understand(PROPOSAL))
    bed_obj = memory.objects["bed_1"]
    xs = sorted(memory.objects[f"nightstand_{i}"].x for i in (1, 2))
    assert xs[0] < bed_obj.x < xs[1]  # one on each side of the bed (bed is against north)
    for i in (1, 2):
        assert footprint_gap(memory, f"nightstand_{i}", "bed_1") <= 1e-6  # flush, not on-grid


def footprint_gap(memory: SpatialMemory, a: str, b: str) -> float:
    from spatialmind.geometry.boxes import footprint

    return footprint(memory.objects[a]).gap(footprint(memory.objects[b]))


def test_beside_an_opening_means_close_to_it() -> None:
    room = Room(
        width=4,
        depth=4,
        openings=[Opening(kind=OpeningKind.WINDOW, wall=Wall.NORTH, offset=2.0, width=1.4)],
    )
    near = obj("desk_1", "desk", 1.2, 0.6, 0.75, 3.3, 3.7)  # flush with the window's end
    assert holds(memory_with(near, room=room), ConstraintType.BESIDE, "desk", "window")
    spec = UnderstandingAgent(MockProvider()).understand(
        "A bedroom with a desk next to the window."
    )
    assert "NEAR(desk, window)" in [c.describe() for c in spec.constraints]


def test_second_nightstand_beside_the_first_is_not_beside_the_bed() -> None:
    first = obj("nightstand_1", "nightstand", 0.45, 0.4, 0.55, 3.025, 3.8)  # right of the bed
    second = obj("nightstand_2", "nightstand", 0.45, 0.4, 0.55, 3.475, 3.8)  # right of that
    m = memory_with(bed(), first, second)
    assert not holds(m, ConstraintType.BESIDE, "nightstand", "bed")
