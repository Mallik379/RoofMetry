"""API-7: shadow and hidden-edge check."""

import copy
import uuid

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.engine import EdgeImage, Outline, edge_check, measure
from app.engine.edge_check import read_edge, strip_half_width
from app.main import create_app
from app.storage import LocalStorage

# A 20 × 20 m flat-ish square roof, 400 px wide, on a 600 × 600 picture (0.05 m/px).
# Roof brightness 170 on ground of 90: every border is a clear step of 80.
TOP, RIGHT, BOTTOM, LEFT = "c1|c2", "c2|c3", "c3|c4", "c1|c4"


def roof() -> dict:
    return {
        "references": [
            {"id": "r1", "a": {"x": 100, "y": 560}, "b": {"x": 500, "y": 560}, "length_m": 20},
            {"id": "r2", "a": {"x": 560, "y": 100}, "b": {"x": 560, "y": 500}, "length_m": 20},
        ],
        "corners": {
            "c1": {"x": 100, "y": 100},
            "c2": {"x": 500, "y": 100},
            "c3": {"x": 500, "y": 500},
            "c4": {"x": 100, "y": 500},
        },
        "sections": [
            {
                "id": "s",
                "label": "A",
                "corners": ["c1", "c2", "c3", "c4"],
                "pitch12": 4,
                "low_edge": ["c3", "c4"],
            }
        ],
    }


def clean() -> np.ndarray:
    gray = np.full((600, 600), 90, np.uint8)
    gray[100:500, 100:500] = 170
    return gray


def black_over_top() -> np.ndarray:
    gray = clean()
    gray[40:170, 60:540] = 20  # a deep black area around the top edge
    return gray


def leaves_over_top(seed: int = 1) -> np.ndarray:
    """Leaf-like speckle: blobs of random size and brightness covering the top border."""
    gray = clean()
    rng = np.random.default_rng(seed)
    for _ in range(2000):
        x, y = int(rng.integers(60, 540)), int(rng.integers(70, 130))
        cv2.circle(gray, (x, y), int(rng.integers(2, 6)), int(rng.integers(40, 200)), -1)
    return gray


def flags(gray: np.ndarray, kind: str = "photo", data: dict | None = None) -> dict:
    result = measure(data or roof(), image=EdgeImage(gray, kind))
    return {e.key: e.unclear for e in result.edges}


# --- Done when: made-up pictures behave -------------------------------------------------


def test_a_clean_border_is_clear():
    assert flags(clean()) == {TOP: None, RIGHT: None, BOTTOM: None, LEFT: None}


def test_a_black_area_is_shadow():
    found = flags(black_over_top())
    assert found[TOP] == "shadow"
    assert found[BOTTOM] is None


def test_leaf_speckle_over_the_border_is_no_clear_line():
    for seed in range(5):  # not one lucky picture
        found = flags(leaves_over_top(seed))
        assert found[TOP] == "no_clear_line", seed
        assert found[BOTTOM] is None and found[RIGHT] is None


def test_grain_over_a_clean_border_stays_clear():
    rng = np.random.default_rng(3)
    grainy = np.clip(clean() + rng.normal(0, 25, (600, 600)), 0, 255).astype(np.uint8)
    assert set(flags(grainy).values()) == {None}


def test_a_drawing_is_never_checked():
    for picture in (black_over_top(), leaves_over_top(), np.zeros((600, 600), np.uint8)):
        result = measure(roof(), image=EdgeImage(picture, "drawing"))
        assert all(e.unclear is None for e in result.edges)
        assert "unclear_edge" not in {i.code for i in result.issues}


def test_without_an_image_nothing_is_checked():
    result = measure(roof())
    assert all(e.unclear is None for e in result.edges)
    assert result.roof_quality is None


# --- Done when: no corner changes when the check runs ------------------------------------


@pytest.mark.parametrize("picture", [clean, black_over_top, leaves_over_top])
def test_no_corner_changes_when_the_check_runs(picture):
    sent = roof()
    sent["corners"]["c2"] = {"x": 500.123456789, "y": 100.3}  # slightly off the border
    before = copy.deepcopy(sent)
    model = Outline.model_validate(sent)
    model_before = model.model_dump()

    gray = picture()
    gray_before = gray.copy()
    result = measure(model, image=EdgeImage(gray, "photo"))

    assert sent == before  # the input is untouched
    assert model.model_dump() == model_before
    assert np.array_equal(gray, gray_before)  # the picture is untouched
    for edge in result.edges:  # every edge still runs between the corners as sent
        a_id, b_id = edge.key.split("|")
        ends = {(edge.a.x, edge.a.y), (edge.b.x, edge.b.y)}
        assert ends == {(sent["corners"][c]["x"], sent["corners"][c]["y"]) for c in (a_id, b_id)}


# --- blocker and review ------------------------------------------------------------------


def test_unclear_edge_without_review_is_a_blocker():
    result = measure(roof(), image=EdgeImage(black_over_top(), "photo"))
    [issue] = [i for i in result.issues if i.code == "unclear_edge"]
    assert issue.level == "blocker" and issue.edge_key == TOP
    assert "confirmed" in issue.message and "estimated" in issue.message
    assert result.can_confirm is False


@pytest.mark.parametrize("review", ["confirmed", "estimated"])
def test_reviewing_an_unclear_edge_clears_the_blocker(review):
    data = roof() | {"edge_notes": {TOP: {"review": review}}}
    result = measure(data, image=EdgeImage(leaves_over_top(), "photo"))
    top = next(e for e in result.edges if e.key == TOP)
    assert top.unclear == "no_clear_line" and top.review == review  # still shown as unclear
    assert "unclear_edge" not in {i.code for i in result.issues}
    assert result.can_confirm is True


def test_estimated_share_is_plan_length_of_estimated_edges_over_all_edges():
    data = roof() | {"edge_notes": {TOP: {"review": "estimated"}}}
    result = measure(data)
    assert result.totals.estimated_share == 0.25  # 400 px of 1,600 px
    # Shared edges count once: a gable whose ridge is estimated.
    from tests.roofs import GABLE, outline

    gable = outline(GABLE)
    gable["edge_notes"] = {"c3|c4": {"review": "estimated"}}
    assert measure(gable).totals.estimated_share == pytest.approx(10 / 46, abs=1e-4)


def test_short_edges_are_not_checked():
    assert read_edge(clean(), (100, 100), (108, 100)) is None
    assert read_edge(clean(), (100, 100), (109, 100)) is not None


def test_edges_outside_the_picture_show_no_line():
    reading = read_edge(clean(), (700, 700), (900, 700))
    assert reading.unclear == "no_clear_line"


def test_the_ends_of_an_edge_are_skipped():
    """A dark corner patch where other edges meet does not decide the edge."""
    gray = clean()
    gray[60:140, 60:140] = 10  # dark only around corner c1
    reading = read_edge(gray, (100, 100), (500, 100))
    assert reading.unclear is None and reading.clear_share >= 0.8


def test_strip_width_in_an_address_project_covers_3_photo_pixels():
    assert strip_half_width(0.05, None) == 7
    assert strip_half_width(0.05, 0.05) == 7
    assert strip_half_width(0.05, 0.3) == 18  # the photo was enlarged 6 times


def test_limits_are_kept_together():
    assert (edge_check.SHADOW_MEDIAN, edge_check.STEP_MIN, edge_check.CLEAR_SHARE) == (55, 14, 0.6)
    assert (edge_check.STRIP_HALF_PX, edge_check.END_SKIP, edge_check.MIN_EDGE_PX) == (7, 0.08, 8)


# --- quality on the roof only ------------------------------------------------------------


def test_roof_quality_looks_at_the_roof_only():
    gray = clean()
    gray[:, :] = 10  # everything dark ...
    gray[100:500, 100:500] = 170  # ... except the roof
    result = measure(roof(), image=EdgeImage(gray, "photo"))
    # Pixels exactly on the outline count as roof: row and column 500 are dark here (0.5%).
    assert result.roof_quality.dark_share == pytest.approx(0.0, abs=0.006)
    assert result.roof_quality.notes == []

    gray[100:400, 100:500] = 10  # now three quarters of the roof is dark
    result = measure(roof(), image=EdgeImage(gray, "photo"))
    assert result.roof_quality.dark_share == pytest.approx(0.75, abs=0.01)
    assert any("the roof" in n for n in result.roof_quality.notes)


def test_roof_quality_needs_a_scale_and_sections():
    no_scale = roof() | {"references": []}
    assert measure(no_scale, image=EdgeImage(clean(), "photo")).roof_quality is None
    no_sections = roof() | {"sections": []}
    assert measure(no_sections, image=EdgeImage(clean(), "photo")).roof_quality is None


# --- through the save endpoint -----------------------------------------------------------


@pytest.fixture
def client(engine, tmp_path, sign_in):
    yield sign_in(
        TestClient(
            create_app(engine, LocalStorage(tmp_path / "data")), raise_server_exceptions=False
        )
    )
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))


def upload(client, gray: np.ndarray, kind: str) -> str:
    png = cv2.imencode(".png", cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR))[1].tobytes()
    response = client.post(
        "/api/projects",
        data={"name": "Roof", "source_kind": kind},
        files={"file": ("roof.png", png, "image/png")},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def save(client, project_id, data, revision=0):
    return client.put(
        f"/api/projects/{project_id}/outline", json={"revision": revision, "outline": data}
    )


def test_saving_on_a_photo_flags_unclear_edges(client):
    project_id = upload(client, leaves_over_top(), "photo")
    body = save(client, project_id, roof()).json()
    top = next(e for e in body["result"]["edges"] if e["key"] == TOP)
    assert top["unclear"] == "no_clear_line"
    assert body["result"]["can_confirm"] is False
    assert body["result"]["roof_quality"]["dark_share"] == 0.0

    data = roof() | {"edge_notes": {TOP: {"type": None, "review": "estimated"}}}
    body = save(client, project_id, data, revision=1).json()
    assert body["result"]["can_confirm"] is True
    assert body["result"]["totals"]["estimated_share"] == 0.25


def test_saving_on_a_drawing_flags_nothing(client):
    project_id = upload(client, black_over_top(), "drawing")
    body = save(client, project_id, roof()).json()
    assert all(e["unclear"] is None for e in body["result"]["edges"])
    assert body["result"]["can_confirm"] is True


def test_saved_corners_are_the_sent_corners_on_a_photo(client):
    project_id = upload(client, black_over_top(), "photo")
    sent = roof()
    sent["corners"]["c2"] = {"x": 500.123456789, "y": 100.3}
    save(client, project_id, sent)
    stored = client.get(f"/api/projects/{project_id}").json()["outline"]["corners"]
    assert stored == sent["corners"]


def test_unknown_project_still_404(client):
    response = save(client, uuid.uuid4(), roof())
    assert response.status_code == 404


def test_reading_all_edges_at_once_equals_reading_one_by_one():
    from app.engine.edge_check import read_edges

    gray = leaves_over_top()
    gray[300:600, 0:300] = 15  # a shadow in one corner as well
    rng = np.random.default_rng(5)
    segments = [((0.0, 0.0), (5.0, 0.0))]  # too short, first in the list
    segments += [((500.0, 120.0), (500.0, 280.0)), ((320.0, 500.0), (480.0, 500.0))]  # borders
    for _ in range(60):
        x1, y1, x2, y2 = (float(v) for v in rng.uniform(-50, 650, 4))
        segments.append(((x1, y1), (x2, y2)))
    together = read_edges(gray, segments)
    assert together[0] is None
    assert together == [read_edge(gray, a, b) for a, b in segments]
    assert {r.unclear for r in together if r} >= {None, "shadow", "no_clear_line"}


def test_a_long_list_of_strips_is_read_in_blocks():
    from app.engine.edge_check import _sample

    gray = np.arange(256, dtype=np.uint8).reshape(16, 16)
    xs = np.tile(np.arange(16, dtype=float), (40000, 1))  # 40,000 rows: over OpenCV's limit
    ys = np.full_like(xs, 3.0)
    assert np.array_equal(_sample(gray, xs, ys), np.tile(gray[3], (40000, 1)))


def test_saving_a_50_section_roof_on_a_large_photo_takes_under_300_ms(client):
    """API-6's promise still holds when the photo check runs, on a 6000 × 4000 photo."""
    import time

    from tests.test_api6 import fifty_sections

    rng = np.random.default_rng(2)
    small = rng.integers(40, 220, (400, 600), dtype=np.uint8)
    photo = cv2.resize(small, (6000, 4000), interpolation=cv2.INTER_NEAREST)  # stays < 40 MB
    project_id = upload(client, photo, "photo")
    data = fifty_sections()
    assert save(client, project_id, data, revision=0).status_code == 200  # warm up
    timings = []
    for revision in (1, 2, 3):
        start = time.perf_counter()
        response = save(client, project_id, data, revision=revision)
        timings.append(time.perf_counter() - start)
        assert response.status_code == 200
    assert any(e["unclear"] for e in response.json()["result"]["edges"])  # the check ran
    print(
        f"50 sections on a 6000 x 4000 photo: {min(timings) * 1000:.0f} to "
        f"{max(timings) * 1000:.0f} ms"
    )
    assert max(timings) < 0.300
