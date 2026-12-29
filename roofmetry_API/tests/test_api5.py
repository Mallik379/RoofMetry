"""API-5: engine part 2, edges."""

import math

import pytest
from pydantic import ValidationError

from app.engine import measure
from app.engine.contract import Outline
from tests.roofs import GABLE, HIP, ROOFS, WING, outline

# The table of API-5: plan area, roof area, ridge, hip, valley, eave, rake.
TABLE = {
    "gable": (80, 89.44, 10, 0, 0, 20, 17.89),
    "hip": (96, 107.33, 4, 24, 0, 40, 0),
    "wing": (112, 125.22, 18, 0, 6, 28, 22.36),
}
TRANSFORMS = {
    "as drawn": {},
    "turned 17°": {"turn_deg": 17},
    "mirrored": {"mirror": True},
    "opposite order": {"reverse": True},
    "turned, mirrored and opposite": {"turn_deg": 17, "mirror": True, "reverse": True},
}


def close(value, expected, share=0.001):
    if expected == 0:
        return abs(value) < 1e-6
    return abs(value - expected) <= abs(expected) * share


def codes(result) -> dict[str, str]:
    return {i.code: i.level for i in result.issues}


def edges_by_type(result) -> dict[str, list]:
    out: dict[str, list] = {}
    for edge in result.edges:
        out.setdefault(edge.type, []).append(edge)
    return out


# --- Done when: the table passes, also turned, mirrored and in opposite order ------------


@pytest.mark.parametrize("transform", TRANSFORMS, ids=list(TRANSFORMS))
@pytest.mark.parametrize("roof_name", ROOFS)
def test_the_table(roof_name, transform):
    plan, area, ridge, hip, valley, eave, rake = TABLE[roof_name]
    result = measure(outline(ROOFS[roof_name], **TRANSFORMS[transform]))
    lengths = result.totals.lengths
    assert close(result.totals.plan_area_m2, plan)
    assert close(result.totals.area_m2, area)
    assert close(lengths["ridge"].length_m, ridge)
    assert close(lengths["hip"].length_m, hip)
    assert close(lengths["valley"].length_m, valley)
    assert close(lengths["eave"].length_m, eave)
    assert close(lengths["rake"].length_m, rake)
    assert result.issues == []
    assert all(edge.type is not None and edge.type == edge.suggested_type for edge in result.edges)
    assert result.can_confirm


def test_gable_edges_one_by_one():
    types = edges_by_type(measure(outline(GABLE)))
    assert [len(types[t]) for t in ("ridge", "eave", "rake")] == [1, 2, 4]
    assert types["ridge"][0].sections == ["sA", "sB"]
    assert all(e.length_m == pytest.approx(4.472, abs=0.001) for e in types["rake"])
    assert all(e.plan_length_m == 4.0 for e in types["rake"])


def test_hip_has_four_hips_of_6_m():
    hips = edges_by_type(measure(outline(HIP)))["hip"]
    assert len(hips) == 4
    assert all(e.length_m == pytest.approx(6.0, abs=0.001) for e in hips)


def test_wing_ridges_and_valleys():
    types = edges_by_type(measure(outline(WING)))
    assert sorted(e.length_m for e in types["ridge"]) == [6.0, 12.0]  # wing ridge 2 m in
    assert [e.length_m for e in types["valley"]] == [3.0, 3.0]


def test_all_edge_types_are_listed_in_the_totals():
    lengths = measure(outline(GABLE)).totals.lengths
    assert set(lengths) == {
        "ridge",
        "hip",
        "valley",
        "eave",
        "rake",
        "high_edge",
        "flat_edge",
        "pitch_break",
        "wall_flashing",
        "step_flashing",
    }
    assert lengths["eave"].count == 2 and lengths["hip"].count == 0


def test_edge_key_and_ends():
    edge = next(e for e in measure(outline(GABLE)).edges if e.key == "c3|c4")
    corners = outline(GABLE)["corners"]
    assert (edge.a.x, edge.a.y) == (corners["c3"]["x"], corners["c3"]["y"])
    assert (edge.b.x, edge.b.y) == (corners["c4"]["x"], corners["c4"]["y"])


# --- the rules one by one -------------------------------------------------------------


def lean_to(**section) -> dict:
    """One 10 × 4 m section (0.05 m per pixel), water running down to the south."""
    return {
        "references": [
            {"id": "r1", "a": {"x": 0, "y": 0}, "b": {"x": 200, "y": 0}, "length_m": 10},
            {"id": "r2", "a": {"x": 0, "y": 0}, "b": {"x": 0, "y": 200}, "length_m": 10},
        ],
        "corners": {
            "n1": {"x": 0, "y": 0},
            "n2": {"x": 200, "y": 0},
            "s2": {"x": 200, "y": 80},
            "s1": {"x": 0, "y": 80},
        },
        "sections": [
            {
                "id": "s",
                "label": "A",
                "corners": ["n1", "n2", "s2", "s1"],
                "pitch12": 6,
                "low_edge": ["s2", "s1"],
                **section,
            }
        ],
    }


def test_lean_to_has_an_eave_a_high_edge_and_rakes():
    edges = {e.key: e.type for e in measure(lean_to()).edges}
    assert edges == {"s1|s2": "eave", "n1|n2": "high_edge", "n2|s2": "rake", "n1|s1": "rake"}


def test_downhill_deg_gives_the_same_as_low_edge():
    by_low_edge = measure(lean_to())
    by_degrees = measure(lean_to(low_edge=None, downhill_deg=180))  # 180 is down the image
    assert [e.type for e in by_low_edge.edges] == [e.type for e in by_degrees.edges]
    assert by_low_edge.totals.lengths == by_degrees.totals.lengths


def test_low_edge_and_downhill_deg_together_is_an_error():
    with pytest.raises(ValidationError, match="both low_edge and downhill_deg"):
        Outline.model_validate(lean_to(downhill_deg=180))


def test_flat_section_has_flat_edges():
    result = measure(lean_to(pitch12=0, low_edge=None))
    assert {e.type for e in result.edges} == {"flat_edge"}
    assert codes(result) == {}  # a flat section needs no direction


def test_two_flat_sections_meet_in_a_pitch_break():
    data = lean_to(pitch12=0, low_edge=None)
    data["corners"] |= {"x1": {"x": 0, "y": 160}, "x2": {"x": 200, "y": 160}}
    data["sections"].append(
        {"id": "t", "label": "B", "corners": ["s1", "s2", "x2", "x1"], "pitch12": 0}
    )
    shared = next(e for e in measure(data).edges if len(e.sections) == 2)
    assert shared.type == "pitch_break"


def test_slope_change_on_the_same_side_is_a_pitch_break():
    """A steep section above a gentle one, both draining south (like a gambrel)."""
    data = lean_to(pitch12=12)
    data["corners"] |= {"x1": {"x": 0, "y": 160}, "x2": {"x": 200, "y": 160}}
    data["sections"][0]["low_edge"] = ["s2", "s1"]
    data["sections"].append(
        {
            "id": "t",
            "label": "B",
            "corners": ["s1", "s2", "x2", "x1"],
            "pitch12": 3,
            "low_edge": ["x2", "x1"],
        }
    )
    shared = next(e for e in measure(data).edges if len(e.sections) == 2)
    assert shared.type == "pitch_break"


def test_section_without_pitch_has_edges_without_type_or_length():
    result = measure(lean_to(pitch12=None))
    assert all(e.type is None and e.length_m is None for e in result.edges)
    assert all(e.plan_length_m is not None for e in result.edges)
    assert all(v.count == 0 for v in result.totals.lengths.values())
    # API-7: the share uses plan lengths, which are known without a pitch.
    assert result.totals.estimated_share == 0


def test_without_scale_types_are_known_but_lengths_are_not():
    result = measure(lean_to() | {"references": []})
    assert {e.type for e in result.edges} == {"eave", "high_edge", "rake"}
    assert all(e.length_m is None and e.plan_length_m is None for e in result.edges)


def test_a_side_is_split_where_another_corner_lies_on_it():
    """A corner 1 pixel off the gable's long side still splits it (T-junction)."""
    data = outline(GABLE)
    corners = data["corners"]
    mid = {"x": (corners["c1"]["x"] + corners["c2"]["x"]) / 2, "y": corners["c1"]["y"] - 1}
    data["corners"]["t"] = mid
    data["corners"]["t2"] = {"x": mid["x"], "y": mid["y"] - 60}
    data["corners"]["t3"] = {"x": mid["x"] + 40, "y": mid["y"] - 60}
    data["sections"].append({"id": "sX", "label": "X", "corners": ["t", "t3", "t2"], "pitch12": 0})
    keys = {e.key for e in measure(data).edges}
    assert "c1|t" in keys and "c2|t" in keys and "c1|c2" not in keys


def test_a_corner_2_pixels_away_does_not_split():
    data = outline(GABLE)
    corners = data["corners"]
    mid = {"x": (corners["c1"]["x"] + corners["c2"]["x"]) / 2, "y": corners["c1"]["y"] - 2}
    data["corners"] |= {
        "t": mid,
        "t2": {"x": mid["x"], "y": mid["y"] - 60},
        "t3": {"x": mid["x"] + 40, "y": mid["y"] - 60},
    }
    data["sections"].append({"id": "sX", "label": "X", "corners": ["t", "t3", "t2"], "pitch12": 0})
    assert "c1|c2" in {e.key for e in measure(data).edges}


# --- one test for each new issue code ---------------------------------------------------


def test_crowded_edge():
    data = outline(GABLE)
    data["corners"]["z"] = {"x": data["corners"]["c3"]["x"] + 100, "y": 1050}
    data["sections"].append({"id": "sZ", "label": "Z", "corners": ["c4", "c3", "z"], "pitch12": 0})
    result = measure(data)
    assert codes(result)["crowded_edge"] == "blocker"
    crowded = next(e for e in result.edges if e.key == "c3|c4")
    assert crowded.type is None and len(crowded.sections) == 3
    assert not result.can_confirm


def test_no_low_edge():
    result = measure(lean_to(low_edge=None))
    assert codes(result) == {"no_low_edge": "blocker"}
    assert all(e.type is None and e.length_m is None for e in result.edges)


def test_low_edge_that_is_not_in_the_section_counts_as_missing():
    assert codes(measure(lean_to(low_edge=["n1", "x9"]))) == {"no_low_edge": "blocker"}


def test_planes_disagree():
    data = outline(HIP)
    for section in data["sections"]:
        if section["label"] == "W":
            section["pitch12"] = 12  # steeper than its neighbours: hips no longer meet
    result = measure(data)
    disagree = [i for i in result.issues if i.code == "planes_disagree"]
    assert disagree and all(i.level == "warning" for i in disagree)
    assert {i.edge_key for i in disagree} == {"a|r1", "d|r1"}


def test_planes_disagree_is_skipped_for_wall_and_step_flashing():
    data = outline(HIP)
    for section in data["sections"]:
        if section["label"] == "W":
            section["pitch12"] = 12
    data["edge_notes"] = {"a|r1": {"type": "wall_flashing"}, "d|r1": {"type": "step_flashing"}}
    assert "planes_disagree" not in codes(measure(data))


def test_near_corners():
    data = lean_to()
    data["corners"]["n2"] = {"x": 3, "y": 2}  # 3.6 px from n1
    data["corners"]["n2b"] = {"x": 200, "y": 0}
    data["sections"][0]["corners"] = ["n1", "n2", "n2b", "s2", "s1"]
    issues = [i for i in measure(data).issues if i.code == "near_corners"]
    assert [(i.level, i.edge_key) for i in issues] == [("warning", "n1|n2")]


# --- a person's type and review ---------------------------------------------------------


def test_person_type_wins_and_suggested_type_stays():
    data = outline(GABLE)
    data["edge_notes"] = {"c2|c3": {"type": "wall_flashing", "review": None}}
    result = measure(data)
    edge = next(e for e in result.edges if e.key == "c2|c3")
    assert (edge.type, edge.suggested_type) == ("wall_flashing", "rake")
    assert result.totals.lengths["wall_flashing"].count == 1
    assert result.totals.lengths["rake"].count == 3


def test_estimated_edges_give_the_estimated_share():
    data = outline(GABLE)
    data["edge_notes"] = {"c2|c3": {"review": "estimated"}, "c3|c5": {"review": "estimated"}}
    result = measure(data)
    rake = math.sqrt(4**2 + 2**2)  # one rake: 4 m plan at 6/12
    assert result.totals.lengths["rake"].estimated_m == pytest.approx(2 * rake, abs=0.01)
    # API-7: plan length of estimated edges over plan length of all edges, each once.
    # Two rakes of 4 m out of ridge 10 + eaves 20 + rakes 4 × 4 = 46 m.
    assert result.totals.estimated_share == pytest.approx(8 / 46, abs=1e-4)
    reviewed = {e.key: e.review for e in result.edges}
    assert reviewed["c2|c3"] == "estimated" and reviewed["c1|c2"] is None
