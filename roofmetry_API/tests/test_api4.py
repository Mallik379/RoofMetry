"""API-4: engine part 1, scale and areas."""

import math

import pytest

from app.engine import ENGINE_VERSION, PhotoScale, Result, measure
from tests.roofs import GABLE, M_PER_PX, ROOFS, outline


def codes(result: Result) -> dict[str, str]:
    return {i.code: i.level for i in result.issues}


def close(value: float, expected: float, share: float = 0.001) -> bool:
    return abs(value - expected) <= abs(expected) * share


def rect(x0, y0, x1, y1, prefix="c") -> dict:
    return {
        f"{prefix}1": {"x": x0, "y": y0},
        f"{prefix}2": {"x": x1, "y": y0},
        f"{prefix}3": {"x": x1, "y": y1},
        f"{prefix}4": {"x": x0, "y": y1},
    }


def simple(**over) -> dict:
    """A 10 × 8 m flat-drawn section with pitch 6 and two good references."""
    base = {
        "references": [
            {"id": "r1", "a": {"x": 0, "y": 0}, "b": {"x": 200, "y": 0}, "length_m": 10.0},
            {"id": "r2", "a": {"x": 0, "y": 0}, "b": {"x": 0, "y": 200}, "length_m": 10.0},
        ],
        "corners": rect(100, 100, 300, 260),
        "sections": [
            {
                "id": "s1",
                "label": "A",
                "corners": ["c1", "c2", "c3", "c4"],
                "pitch12": 6,
                "low_edge": ["c1", "c2"],
            }
        ],
        "waste_pct": 10,
    }
    base.update(over)
    return base


# --- Done when: the area rows of the API-5 table ---------------------------------------

TRANSFORMS = {
    "as drawn": {},
    "turned 17°": {"turn_deg": 17},
    "mirrored": {"mirror": True},
    "opposite order": {"reverse": True},
    "all three": {"turn_deg": 17, "mirror": True, "reverse": True},
}


@pytest.mark.parametrize("transform", TRANSFORMS, ids=list(TRANSFORMS))
@pytest.mark.parametrize("roof_name", ROOFS)
def test_area_rows_of_the_table(roof_name, transform):
    roof = ROOFS[roof_name]
    result = measure(outline(roof, **TRANSFORMS[transform]))
    assert close(result.scale.m_per_px, M_PER_PX, 1e-9)
    assert result.scale.source == "lengths"
    assert close(result.totals.plan_area_m2, roof["plan"])
    assert close(result.totals.area_m2, roof["area"])
    assert close(sum(s.area_m2 for s in result.sections), roof["area"])
    assert result.totals.by_pitch[0].pitch12 == 6
    assert close(result.totals.by_pitch[0].area_m2, roof["area"])
    assert close(result.totals.area_with_waste_m2, roof["area"] * 1.10)
    assert result.issues == []
    assert result.can_confirm


def test_gable_numbers_in_detail():
    result = measure(outline(GABLE))
    assert result.engine_version == ENGINE_VERSION
    assert [(s.label, s.plan_area_m2, s.area_m2) for s in result.sections] == [
        ("A", 40.0, 44.72),
        ("B", 40.0, 44.72),
    ]
    assert result.totals.area_with_waste_m2 == 98.39  # 89.44 × 1.10
    # From API-5 on the edges are measured too (tested in test_api5.py).
    assert len(result.edges) == 7 and result.totals.estimated_share == 0


def test_roof_area_formula():
    for pitch in (0, 3, 6, 12, 24):
        result = measure(
            simple(sections=[{"id": "s1", "corners": ["c1", "c2", "c3", "c4"], "pitch12": pitch}])
        )
        assert close(result.totals.area_m2, 80 * math.sqrt(1 + (pitch / 12) ** 2))


def test_least_squares_scale_and_reference_errors():
    # 200 px = 10 m and 210 px = 10 m: k = (200·10 + 210·10) / (200² + 210²).
    result = measure(
        simple(
            references=[
                {"id": "r1", "a": {"x": 0, "y": 0}, "b": {"x": 200, "y": 0}, "length_m": 10.0},
                {"id": "r2", "a": {"x": 0, "y": 0}, "b": {"x": 0, "y": 210}, "length_m": 10.0},
            ]
        )
    )
    k = (200 * 10 + 210 * 10) / (200**2 + 210**2)
    assert close(result.scale.m_per_px, k, 1e-7)
    r1, r2 = result.scale.references
    assert r1.measured_m == round(200 * k, 3) and r2.measured_m == round(210 * k, 3)
    assert r1.error_pct == round((200 * k - 10) / 10 * 100, 2)
    assert r1.error_pct < 0 < r2.error_pct


def test_output_dumps_to_the_contract_shape():
    data = measure(outline(GABLE)).model_dump()
    assert set(data) == {
        "engine_version",
        "scale",
        "sections",
        "edges",
        "totals",
        "issues",
        "can_confirm",
        "roof_quality",
        "photo_quality",  # added in API-7
    }
    assert set(data["totals"]) == {
        "plan_area_m2",
        "area_m2",
        "waste_pct",
        "area_with_waste_m2",
        "lengths",
        "by_pitch",
        "estimated_share",
    }
    assert set(data["scale"]["references"][0]) == {"id", "given_m", "measured_m", "error_pct"}


def test_same_input_same_output():
    assert measure(outline(ROOFS["wing"])) == measure(outline(ROOFS["wing"]))


# --- Done when: one test for each issue code ---------------------------------------------


def test_no_scale():
    result = measure(simple(references=[]))
    assert codes(result) == {"no_scale": "blocker"}
    assert result.scale.source is None and result.scale.m_per_px is None
    assert result.totals.plan_area_m2 is None and result.sections[0].plan_area_m2 is None
    assert not result.can_confirm


def test_one_reference_still_shows_live_numbers():
    result = measure(simple(references=simple()["references"][:1]))
    assert codes(result) == {"one_reference": "blocker"}
    assert result.totals.plan_area_m2 == 80.0  # live numbers with one length
    assert not result.can_confirm


def test_references_same_direction():
    refs = [
        {"id": "r1", "a": {"x": 0, "y": 0}, "b": {"x": 200, "y": 0}, "length_m": 10.0},
        {"id": "r2", "a": {"x": 0, "y": 50}, "b": {"x": 200, "y": 120}, "length_m": 10.59},
    ]  # about 19° apart
    assert codes(measure(simple(references=refs)))["references_same_direction"] == "blocker"


def test_references_45_degrees_apart_are_enough():
    refs = [
        {"id": "r1", "a": {"x": 0, "y": 0}, "b": {"x": 200, "y": 0}, "length_m": 10.0},
        {
            "id": "r2",
            "a": {"x": 0, "y": 0},
            "b": {"x": 100, "y": 100},
            "length_m": math.hypot(100, 100) * 0.05,
        },
    ]
    assert codes(measure(simple(references=refs))) == {}


@pytest.mark.parametrize(("second_px", "level"), [(210, "warning"), (230, "blocker")])
def test_references_disagree(second_px, level):
    refs = [
        {"id": "r1", "a": {"x": 0, "y": 0}, "b": {"x": 200, "y": 0}, "length_m": 10.0},
        {"id": "r2", "a": {"x": 0, "y": 0}, "b": {"x": 0, "y": second_px}, "length_m": 10.0},
    ]
    assert codes(measure(simple(references=refs))) == {"references_disagree": level}


def test_references_agreeing_within_1_5_percent_give_no_issue():
    refs = [
        {"id": "r1", "a": {"x": 0, "y": 0}, "b": {"x": 200, "y": 0}, "length_m": 10.0},
        {"id": "r2", "a": {"x": 0, "y": 0}, "b": {"x": 0, "y": 204}, "length_m": 10.0},
    ]
    assert codes(measure(simple(references=refs))) == {}


def test_coarse_image_upload():
    # 20 px = 10 m: half a metre per pixel.
    refs = [
        {"id": "r1", "a": {"x": 0, "y": 0}, "b": {"x": 20, "y": 0}, "length_m": 10.0},
        {"id": "r2", "a": {"x": 0, "y": 0}, "b": {"x": 0, "y": 20}, "length_m": 10.0},
    ]
    assert codes(measure(simple(references=refs))) == {"coarse_image": "warning"}


def test_coarse_image_address_photo():
    result = measure(simple(references=[]), PhotoScale(m_per_px=0.05, source_m_per_px=0.30))
    assert codes(result) == {"coarse_image": "warning"}
    fine = measure(simple(references=[]), PhotoScale(m_per_px=0.05, source_m_per_px=0.15))
    assert codes(fine) == {}


def test_no_sections():
    result = measure(simple(sections=[]))
    assert codes(result) == {"no_sections": "blocker"}
    assert result.totals.plan_area_m2 is None and result.totals.area_m2 is None


@pytest.mark.parametrize(
    "corners",
    [
        ["c1", "c3", "c2", "c4"],  # crosses itself (a bow tie)
        ["c1", "c2"],  # too few corners
        ["c1", "c2", "c9"],  # a corner that does not exist
        ["c1", "c2", "c3", "c1"],  # the same corner twice
    ],
)
def test_bad_shape(corners):
    result = measure(simple(sections=[{"id": "s1", "corners": corners, "pitch12": 6}]))
    assert codes(result) == {"bad_shape": "blocker"}
    assert result.issues[0].section_id == "s1"
    assert result.sections[0].plan_area_m2 is None
    assert result.totals.plan_area_m2 is None


def test_bad_shape_with_no_area():
    corners = {"c1": {"x": 0, "y": 0}, "c2": {"x": 100, "y": 0}, "c3": {"x": 200, "y": 0}}
    result = measure(
        simple(
            corners=corners, sections=[{"id": "s1", "corners": ["c1", "c2", "c3"], "pitch12": 6}]
        )
    )
    assert codes(result) == {"bad_shape": "blocker"}
    assert "no area" in result.issues[0].message


def two_sections_overlapping_by(px: float) -> dict:
    # B is shifted 50 px down, so no corners almost touch (that would be near_corners).
    corners = {**rect(0, 0, 200, 200, "a"), **rect(200 - px, 50, 400, 250, "b")}
    return simple(
        corners=corners,
        sections=[
            {
                "id": "s1",
                "label": "A",
                "corners": ["a1", "a2", "a3", "a4"],
                "pitch12": 6,
                "low_edge": ["a1", "a2"],
            },
            {
                "id": "s2",
                "label": "B",
                "corners": ["b1", "b2", "b3", "b4"],
                "pitch12": 6,
                "low_edge": ["b1", "b2"],
            },
        ],
    )


@pytest.mark.parametrize(("px", "level"), [(2, "warning"), (20, "blocker")])
def test_overlap(px, level):
    result = measure(two_sections_overlapping_by(px))
    assert codes(result) == {"overlap": level}
    assert "Section A and section B overlap" in result.issues[0].message


def test_sections_sharing_an_edge_do_not_overlap():
    assert codes(measure(two_sections_overlapping_by(0))) == {}


def test_tiny_overlap_is_ignored():
    assert codes(measure(two_sections_overlapping_by(0.5))) == {}  # 0.125 % of the roof


def test_no_pitch_makes_the_total_null_not_partial():
    result = measure(
        outline(GABLE)
        | {
            "sections": [
                {**s, "pitch12": None} if s["label"] == "B" else s
                for s in outline(GABLE)["sections"]
            ]
        }
    )
    assert codes(result) == {"no_pitch": "blocker"}
    assert result.issues[0].section_id == "sB"
    assert result.totals.plan_area_m2 == 80.0
    assert result.totals.area_m2 is None
    assert result.totals.area_with_waste_m2 is None
    a, b = result.sections
    assert a.area_m2 == 44.72 and b.area_m2 is None and b.plan_area_m2 == 40.0


def test_steep_pitch():
    result = measure(
        simple(
            sections=[
                {
                    "id": "s1",
                    "corners": ["c1", "c2", "c3", "c4"],
                    "pitch12": 30,
                    "low_edge": ["c1", "c2"],
                }
            ]
        )
    )
    assert codes(result) == {"steep_pitch": "warning"}
    assert result.can_confirm  # a warning does not block


def test_photo_scale_uses_the_map_and_references_only_check():
    result = measure(simple(references=[]), PhotoScale(m_per_px=0.05))
    assert result.scale.source == "map" and result.scale.m_per_px == 0.05
    assert codes(result) == {}  # no reference is needed
    assert result.totals.plan_area_m2 == 80.0
    # A known length that disagrees is reported, but never changes the map scale.
    off = [{"id": "r1", "a": {"x": 0, "y": 0}, "b": {"x": 200, "y": 0}, "length_m": 12.0}]
    checked = measure(simple(references=off), PhotoScale(m_per_px=0.05))
    assert checked.scale.m_per_px == 0.05
    assert codes(checked) == {"references_disagree": "blocker"}
