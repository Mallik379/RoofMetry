"""API-12: rating the photos of a roof and picking the best."""

import uuid
from dataclasses import dataclass, field, replace
from datetime import date

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import null, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app import rating
from app.engine import PhotoScale, measure
from app.grid import GeoImage, Grid, building_rings, grid_for
from app.main import create_app
from app.models import DEFAULT_COMPANY_ID, Image, Location, Outline
from app.projects import create_project
from app.rating import find_shift, pick_anyway, pick_best, rate
from app.sources import PhotoFound, PhotoSource, SourceDown
from app.sources.states import KENTUCKY
from app.storage import LocalStorage
from app.worker import Worker
from tests import files
from tests.geophotos import CENTRE, building, geojson
from tests.test_api2 import upload
from tests.test_api11_sources import MapServer, with_server

TODAY = date(2026, 6, 30)
ROOF = geojson(building(10, 8))  # 10 x 8 m
GRID = grid_for(*CENTRE, ROOF)
M = GRID.m_per_px


# --- made-up photos of the same roof ----------------------------------------------------


def clear(shift=(0, 0), grid: Grid = GRID, shape=ROOF) -> np.ndarray:
    """A bright roof on darker ground, with a little grain."""
    noise = np.random.default_rng(7).normal(0, 3, (grid.height_px, grid.width_px))
    gray = np.full((grid.height_px, grid.width_px), 90.0)
    mask = np.zeros(gray.shape, np.uint8)
    for ring in building_rings(shape, grid):
        cv2.fillPoly(mask, [np.round(ring + shift - 0.5).astype(np.int32)], 1)
    gray[mask > 0] = 170
    return np.dstack([np.clip(gray + noise, 0, 255).astype(np.uint8)] * 3)


def half_black() -> np.ndarray:
    picture = clear()
    picture[:, GRID.width_px // 2 :] = 12
    return picture


def under_speckle(seed=1) -> np.ndarray:
    """Leaf-like blobs of random size and brightness over the whole roof and its borders."""
    picture = clear()
    rng = np.random.default_rng(seed)
    [ring] = building_rings(ROOF, GRID)
    (x0, y0), (x1, y1) = ring.min(axis=0) - 25, ring.max(axis=0) + 25
    for _ in range(9000):
        at = int(rng.uniform(x0, x1)), int(rng.uniform(y0, y1))
        cv2.circle(picture, at, int(rng.integers(2, 6)), [int(rng.integers(40, 200))] * 3, -1)
    return picture


def rated(picture, taken=date(2026, 3, 1), source=0.0762, **kw) -> rating.Rating:
    return rate(picture, kw.pop("grid", GRID), kw.pop("shape", ROOF), source, taken, TODAY, **kw)


@dataclass
class RoofPhotos(PhotoSource):
    """A source whose photos are the made-up pictures, by year."""

    name: str = "Fake state"
    attribution: str = "Fake state imagery"
    pictures: dict[int, np.ndarray] = field(default_factory=dict)
    pixel: float = 0.0762

    def list_photos(self, lon, lat, grid):
        return [
            PhotoFound(self.name, str(y), date(y, 3, 1), date(y, 3, 1), f"Fake {y}", self.pixel)
            for y in self.pictures
        ]

    def fetch(self, found, grid):
        place = (M, 0.0, -GRID.width_px / 2 * M, 0.0, -M, GRID.height_px / 2 * M)
        return GeoImage(self.pictures[int(found.ref)], grid.crs, place)


# --- Done when: the clear photo is picked -----------------------------------------------


def test_the_clear_photo_is_picked_also_when_three_years_older():
    photos = [
        (rated(half_black(), date(2026, 3, 1)), date(2026, 3, 1)),
        (rated(under_speckle(), date(2025, 3, 1)), date(2025, 3, 1)),
        (rated(clear(), date(2023, 3, 1)), date(2023, 3, 1)),
    ]
    black, speckle, good = (r for r, _ in photos)
    assert pick_best(photos) == 2
    assert good.border_visible == 1.0 and good.reasons == []
    assert black.border_visible < 0.6 and "borders_in_shadow" in black.reasons
    assert black.dark_share > 0.4
    assert speckle.border_visible < 0.6 and "borders_hidden" in speckle.reasons
    assert good.score > max(black.score, speckle.score) + 20


def test_speckle_never_beats_a_clear_photo():
    """Thirty different patterns: leaves must not pass as a border by chance."""
    old_but_clear = rated(clear(), date(2023, 3, 1)).score
    for seed in range(1, 31):
        found = rated(under_speckle(seed))
        assert found.border_visible < 0.6, seed
        assert found.score < old_but_clear - rating.CLOSE_SCORE, seed


def test_the_worker_selects_the_clear_photo_and_stores_every_rating(client, engine, storage):
    project_id = prepared(
        engine, storage, {2026: half_black(), 2025: under_speckle(), 2023: clear()}
    )
    body = client.get(f"/api/projects/{project_id}").json()
    assert [(i["captured_to"][:4], i["selected"]) for i in body["images"]] == [
        ("2023", True), ("2026", False), ("2025", False),
    ]  # fmt: skip
    for image in body["images"]:
        assert set(image["rating"]) == {
            "score", "usable", "border_visible", "dark_share", "trees", "blur",
            "shift_px", "match", "reasons",
        }  # fmt: skip
    assert body["image"] is not None and body["images"][0]["rating"]["usable"] is True
    sizes = {(i["width_px"], i["height_px"]) for i in body["images"]}
    assert sizes == {(GRID.width_px, GRID.height_px)}  # one grid: the view need not move


# --- lining up --------------------------------------------------------------------------


@pytest.mark.parametrize("shift", [(0, 0), (6, -4), (-31, 22), (40, 40)])
def test_the_roof_is_found_beside_its_map_position(shift):
    found = rated(clear(shift))
    assert found.match > 2
    assert np.abs(np.array(found.shift_px) - shift).max() <= 1
    assert found.border_visible == 1.0  # rated where the roof is, not where the map says


def test_shift_is_found_on_a_coarse_photo():
    small = cv2.resize(clear((14, -20)), None, fx=1 / 6, fy=1 / 6, interpolation=cv2.INTER_AREA)
    picture = cv2.resize(small, (GRID.width_px, GRID.height_px), interpolation=cv2.INTER_CUBIC)
    found = rated(picture, source=0.30)
    assert np.abs(np.array(found.shift_px) - (14, -20)).max() <= 3
    assert found.blur < 0.6  # enlarged onto the grid, but as sharp as its pixels allow
    assert found.border_visible == 1.0


@pytest.mark.parametrize("seed", range(5))
def test_no_clear_fit_means_no_shift(seed):
    noise = np.random.default_rng(seed).integers(60, 160, (GRID.height_px, GRID.width_px))
    picture = np.dstack([noise.astype(np.uint8)] * 3)
    found = rated(picture)
    assert found.match < rating.MIN_MATCH and found.shift_px == [0, 0]
    assert "not_aligned" in found.reasons


def test_an_even_picture_has_no_fit():
    gray = np.full((GRID.height_px, GRID.width_px), 100, np.uint8)
    assert find_shift(gray, building_rings(ROOF, GRID), M, 0.0762) == ((0, 0), 1.0)


def test_a_building_near_the_photo_edge_does_not_crash():
    ring = np.array([[0, 0], [100, 0], [100, 80], [0, 80]], dtype=float)
    gray = clear()[:, :, 0][:90, :110]
    find_shift(gray, [ring], M, 0.0762)


# --- points and limits ------------------------------------------------------------------


def test_a_perfect_photo_has_100_points():
    assert rated(clear(), TODAY, source=0.075).score == 100


@pytest.mark.parametrize(
    ("change", "lost"),
    [({"taken": date(2022, 6, 30)}, 5), ({"source": 0.2125}, 5), ({"taken": date(2018, 7, 1)}, 10)],
)
def test_points_for_age_and_detail(change, lost):
    facts = {"taken": TODAY, "source": 0.075} | change
    assert rated(clear(), **facts).score == pytest.approx(100 - lost, abs=1)


def test_half_the_allowed_darkness_costs_half_the_points():
    picture = clear()
    [ring] = building_rings(ROOF, GRID)
    x0, x1 = ring[:, 0].min(), ring[:, 0].max()
    cut = slice(int(x0 + 0.4 * (x1 - x0)), int(x0 + 0.6 * (x1 - x0)))  # 20% of the roof
    rows = slice(int(ring[:, 1].min()) + 12, int(ring[:, 1].max()) - 12)
    picture[rows, cut] = 10
    found = rated(picture, TODAY, source=0.075)
    assert found.border_visible == 1.0
    light = found.score - 80
    assert light == pytest.approx(20 * (1 - found.dark_share / 0.4), abs=1)
    assert 0.12 < found.dark_share < 0.2


def missing_strip(share: float) -> np.ndarray:
    covered = np.full((GRID.height_px, GRID.width_px), True)
    [ring] = building_rings(ROOF, GRID)
    x0, x1 = ring[:, 0].min(), ring[:, 0].max()
    covered[:, : round(x0 + share * (x1 - x0))] = False
    return covered


def test_unusable_when_part_of_the_roof_is_missing():
    assert rated(clear(), covered=missing_strip(0.005)).usable
    found = rated(clear(), covered=missing_strip(0.03))
    assert not found.usable and "incomplete" in found.reasons


@pytest.mark.parametrize(
    ("facts", "usable", "reason"),
    [
        ({"source": 0.34}, True, "coarse"),
        ({"source": 0.36}, False, "coarse"),
        ({"taken": date(2018, 8, 1)}, True, "old"),
        ({"taken": date(2018, 5, 1)}, False, "old"),
    ],
)
def test_unusable_when_too_coarse_or_too_old(facts, usable, reason):
    found = rated(clear(), **facts)
    assert found.usable is usable and reason in found.reasons


def test_unusable_when_too_blurred():
    picture = cv2.GaussianBlur(clear(), (0, 0), 25)
    found = rated(picture)
    assert found.blur > rating.MAX_BLUR
    assert not found.usable and "blurred" in found.reasons


def score(points: int, usable=True) -> rating.Rating:
    return replace(rated(clear()), score=points, usable=usable)


def test_scores_within_three_points_the_newer_wins():
    old, new = date(2023, 1, 1), date(2025, 1, 1)
    assert pick_best([(score(83), old), (score(80), new)]) == 1
    assert pick_best([(score(84), old), (score(80), new)]) == 0
    assert pick_best([(score(99, usable=False), new), (score(20), old)]) == 1
    assert pick_best([(score(99, usable=False), new)]) is None
    assert pick_best([]) is None


def test_the_best_of_the_poor_photos():
    old, new = date(2015, 3, 1), date(2025, 3, 1)
    poor = [(score(30, usable=False), new), (score(60, usable=False), old)]
    assert pick_best(poor) is None and pick_anyway(poor) == 1
    assert pick_anyway([(score(30, usable=False), old), (score(30, usable=False), new)]) == 1
    half = replace(score(90, usable=False), reasons=["incomplete"])
    assert pick_anyway([(half, new), *poor]) == 2  # all of the roof before a good half
    assert pick_anyway([(half, new)]) == 0 and pick_anyway([]) is None


def test_trees_are_shown_but_not_scored():
    picture = clear()
    leaves = np.full(picture.shape[:2], 100, np.uint8)
    [ring] = building_rings(ROOF, GRID)
    middle = int(ring[:, 0].mean())
    picture[:, middle:, 0] = 60  # red
    leaves[:, middle:] = 180  # infrared: 0.5
    with_band = rated(picture, infrared=leaves)
    without = rated(picture)
    assert with_band.trees == pytest.approx(0.5, abs=0.02)
    assert "trees_over_roof" in with_band.reasons
    assert without.trees is None and with_band.score == without.score


def test_dark_shingles_and_shadow_are_not_trees():
    """Seen on real photos: a high ratio, but dark in infrared."""
    dark = np.full((GRID.height_px, GRID.width_px, 3), 25, np.uint8)
    infrared = np.full(dark.shape[:2], 70, np.uint8)
    assert rated(dark, infrared=infrared).trees == 0


def test_without_a_map_outline_borders_are_not_invented():
    grid = grid_for(*CENTRE, None)
    found = rated(clear(grid=grid), TODAY, source=0.075, grid=grid, shape=None)
    assert found.border_visible is None and found.match is None
    assert "no_outline" in found.reasons and found.score == 100 and found.shift_px == [0, 0]


def test_a_building_of_two_parts():
    a = building(10, 8)
    b = [(lon + 0.0003, lat) for lon, lat in a]
    shape = {"type": "MultiPolygon", "coordinates": [[[*r, r[0]]] for r in (a, b)]}
    grid = grid_for(*CENTRE, shape)
    found = rated(clear((5, 5), grid, shape), grid=grid, shape=shape)
    assert np.abs(np.array(found.shift_px) - 5).max() <= 1 and found.border_visible == 1.0


# --- infrared from the sources ----------------------------------------------------------


def test_infrared_is_asked_for_separately_and_may_fail():
    lon, lat = -84.4956, 38.0448
    grid = grid_for(lon, lat, None)
    server = MapServer(catalogue=[(1, "A_2024", 1)])
    source = with_server(KENTUCKY, server)
    found = source.list_photos(lon, lat, grid)[0]
    photo = source.fetch(found, grid)
    band = source.infrared(found, grid, photo)
    assert band.shape == photo.pixels.shape[:2]
    assert [p["bandIds"] for _, p in server.exports] == ["0,1,2", "3"]
    # The same place: same top left corner, and at most one coarse pixel larger.
    a, b = ([float(v) for v in p["bbox"].split(",")] for _, p in server.exports)
    pixel = (b[2] - b[0]) / int(server.exports[1][1]["size"].split(",")[0])
    assert (b[0], b[3]) == (a[0], a[3])
    assert 0 <= b[2] - a[2] < pixel and 0 <= a[1] - b[1] < pixel

    def down(source, url, params, timeout):
        raise SourceDown(source)

    source.get = down
    assert source.infrared(found, grid, photo) is None  # only advice: never fails a photo


# --- the endpoints ----------------------------------------------------------------------


@pytest.fixture
def storage(tmp_path) -> LocalStorage:
    return LocalStorage(tmp_path / "data")


@pytest.fixture
def client(engine, storage, sign_in):
    yield sign_in(TestClient(create_app(engine, storage), raise_server_exceptions=False))
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))


def prepared(engine, storage, pictures: dict[int, np.ndarray], **source) -> uuid.UUID:
    """An address project whose photos the worker has collected. These tests draw by hand,
    so the automatic drawing (API-14) is taken away again."""
    with Session(engine) as s:
        project = create_project(s, DEFAULT_COMPANY_ID, "Lot 7")
        s.add(
            Location(
                project_id=project.id,
                label="x",
                lon=CENTRE[0],
                lat=CENTRE[1],
                match="exact",
                geocoder="overture",
                building=ROOF,
            )
        )
        s.commit()
        project_id = project.id
    sessions = sessionmaker(engine, expire_on_commit=False)
    photos = RoofPhotos(pictures=pictures, **source)
    Worker(sessions, storage, [photos], waits=(0,), today=lambda: TODAY).work_one()
    with engine.begin() as conn:
        conn.execute(update(Outline).values(revision=0, data={}, result={}))
        conn.execute(update(Location).values(draft=None))
    return project_id


def drawing(**extra) -> dict:
    """The roof as a person would draw it on the photo: 10 x 8 m."""
    x0, y0 = GRID.width_px / 2 - 5 / M, GRID.height_px / 2 - 4 / M
    x1, y1 = x0 + 10 / M, y0 + 8 / M
    return {
        "corners": {
            "c1": {"x": x0, "y": y0},
            "c2": {"x": x1, "y": y0},
            "c3": {"x": x1, "y": y1},
            "c4": {"x": x0, "y": y1},
        },
        "sections": [{"id": "s", "label": "A", "corners": ["c1", "c2", "c3", "c4"], "pitch12": 0}],
    } | extra


def save(client, project_id, revision=0, **extra):
    body = {"revision": revision, "outline": drawing(**extra)}
    return client.put(f"/api/projects/{project_id}/outline", json=body)


def pick(client, project_id, image_id, revision):
    body = {"image_id": str(image_id), "revision": revision}
    return client.put(f"/api/projects/{project_id}/image", json=body)


def test_a_10_by_8_m_roof_measures_80_m2_without_a_known_length(client, engine, storage):
    project_id = prepared(engine, storage, {2025: clear()})
    response = save(client, project_id)
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["scale"]["source"] == "map" and result["scale"]["m_per_px"] == M
    assert result["totals"]["plan_area_m2"] == pytest.approx(80.0, abs=0.01)
    assert result["totals"]["area_m2"] == pytest.approx(80.0, abs=0.01)
    assert result["can_confirm"] is True

    confirmed = client.post(f"/api/projects/{project_id}/confirm", json={"revision": 1})
    assert confirmed.status_code == 201
    assert confirmed.json()["area_m2"] == pytest.approx(80.0, abs=0.01)


@pytest.mark.parametrize(("length", "level"), [(10.0, None), (10.3, "warning"), (12, "blocker")])
def test_a_known_length_only_checks_the_map_scale(client, engine, storage, length, level):
    project_id = prepared(engine, storage, {2025: clear()})
    corners = drawing()["corners"]
    line = {"id": "r", "a": corners["c1"], "b": corners["c2"], "length_m": length}
    result = save(client, project_id, references=[line]).json()["result"]
    assert result["scale"]["source"] == "map" and result["scale"]["m_per_px"] == M
    assert result["totals"]["area_m2"] == pytest.approx(80.0, abs=0.01)
    found = {i["code"]: i["level"] for i in result["issues"]}
    assert found.get("references_disagree") == level
    assert "one_reference" not in found


def test_an_upload_still_needs_known_lengths(client):
    project_id = upload(client, files.picture("PNG")).json()["id"]
    result = save(client, project_id).json()["result"]
    assert result["scale"]["source"] is None
    assert "no_scale" in {i["code"] for i in result["issues"]}


def test_switching_photos_moves_no_corner(client, engine, storage):
    project_id = prepared(engine, storage, {2025: clear(), 2024: clear((40, -40))})
    awkward = drawing()["corners"]
    awkward["c1"] = {"x": 241.12345678901234, "y": 240}
    notes = {
        "c1|c2": {"type": None, "review": "confirmed"},
        "c2|c3": {"type": "wall_flashing", "review": "estimated"},
    }
    save(client, project_id, corners=awkward, edge_notes=notes, waste_pct=7)
    before = client.get(f"/api/projects/{project_id}").json()
    other = next(i for i in before["images"] if not i["selected"])

    response = pick(client, project_id, other["id"], 1)
    assert response.status_code == 200
    after = response.json()
    assert after == client.get(f"/api/projects/{project_id}").json()
    assert after["images"][0]["id"] == other["id"] and after["images"][0]["selected"]
    assert sum(i["selected"] for i in after["images"]) == 1
    assert after["revision"] == 2
    assert after["outline"]["corners"] == before["outline"]["corners"] == awkward
    assert after["outline"]["sections"] == before["outline"]["sections"]
    assert after["outline"]["waste_pct"] == 7
    # Decisions about edges were made on the other photo; the edge type is no such decision.
    assert after["outline"]["edge_notes"] == {"c2|c3": {"type": "wall_flashing", "review": None}}
    assert all(e["review"] is None for e in after["result"]["edges"])
    # Measured again on the new photo, where the roof lies elsewhere: borders are unclear.
    assert "unclear_edge" not in {i["code"] for i in before["result"]["issues"]}
    assert "unclear_edge" in {i["code"] for i in after["result"]["issues"]}

    # And back again: still the same corners.
    back = pick(client, project_id, before["images"][0]["id"], 2).json()
    assert back["outline"]["corners"] == awkward and back["revision"] == 3


def test_switching_a_confirmed_project_makes_it_a_draft(client, engine, storage):
    project_id = prepared(engine, storage, {2025: clear(), 2024: clear()})
    save(client, project_id)
    client.post(f"/api/projects/{project_id}/confirm", json={"revision": 1})
    body = client.get(f"/api/projects/{project_id}").json()
    assert body["status"] == "confirmed"
    assert pick(client, project_id, body["images"][1]["id"], 1).json()["status"] == "draft"
    history = client.get(f"/api/projects/{project_id}/measurements").json()
    assert [h["version"] for h in history] == [1]


def test_picking_with_nothing_to_draw_from_leaves_the_outline_empty(client, engine, storage):
    """No heights and no map outline. (With one of them API-14 draws; tested there.)"""
    project_id = prepared(engine, storage, {2025: clear(), 2024: clear()})
    with engine.begin() as conn:
        conn.execute(update(Location).values(building=null()))
    other = client.get(f"/api/projects/{project_id}").json()["images"][1]["id"]
    body = pick(client, project_id, other, 0).json()
    assert body["images"][0]["id"] == other
    assert (body["revision"], body["outline"], body["result"]) == (0, {}, {})


def test_without_a_good_photo_the_best_one_is_shown_and_can_be_changed(client, engine, storage):
    project_id = prepared(engine, storage, {2025: clear(), 2024: clear()}, pixel=0.5)
    url = f"/api/projects/{project_id}"
    body = client.get(url).json()
    assert body["image"] and body["location"]["prep"]["status"] == "ready"
    assert [i["selected"] for i in body["images"]] == [True, False]
    assert [i["rating"]["usable"] for i in body["images"]] == [False, False]
    assert client.get(f"{url}/image").status_code == 200
    chosen = body["images"][1]["id"]
    after = pick(client, project_id, chosen, body["revision"]).json()
    assert after["images"][0]["id"] == chosen and after["images"][0]["selected"]


def test_looking_at_another_photo_does_not_select_it(client, engine, storage):
    project_id = prepared(engine, storage, {2025: clear(), 2024: half_black()})
    url = f"/api/projects/{project_id}"
    before = client.get(url).json()
    other = before["images"][1]["id"]
    selected = client.get(f"{url}/image")
    shown = client.get(f"{url}/image", params={"image_id": other})
    assert shown.status_code == 200 and shown.content != selected.content
    assert shown.headers["etag"] != selected.headers["etag"]
    bright = client.get(f"{url}/image", params={"image_id": other, "version": "brightened"})
    assert bright.status_code == 200 and bright.content != shown.content
    assert client.get(url).json() == before


def test_refused_switches_change_nothing(client, engine, storage):
    project_id = prepared(engine, storage, {2025: clear(), 2024: clear()})
    elsewhere = prepared(engine, storage, {2025: clear()})
    save(client, project_id)
    before = client.get(f"/api/projects/{project_id}").json()
    other = before["images"][1]["id"]
    foreign = client.get(f"/api/projects/{elsewhere}").json()["images"][0]["id"]

    def code(response):
        return response.status_code, response.json()["code"]

    assert code(pick(client, project_id, other, 0)) == (409, "revision_conflict")
    assert code(pick(client, project_id, foreign, 1)) == (404, "image_not_found")
    assert code(pick(client, uuid.uuid4(), other, 1)) == (404, "project_not_found")
    url = f"/api/projects/{project_id}/image"
    assert code(client.get(url, params={"image_id": foreign})) == (404, "image_not_found")
    assert client.get(f"/api/projects/{project_id}").json() == before
    # Choosing the photo that is already selected is fine and changes nothing.
    same = pick(client, project_id, before["images"][0]["id"], 1)
    assert same.status_code == 200 and same.json() == before


def test_the_photo_stays_when_the_switch_fails_halfway(client, engine, storage, monkeypatch):
    project_id = prepared(engine, storage, {2025: clear(), 2024: clear()})
    save(client, project_id)
    before = client.get(f"/api/projects/{project_id}").json()

    def fail(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr("app.routes.projects.save_outline", fail)
    assert pick(client, project_id, before["images"][1]["id"], 1).status_code == 500
    monkeypatch.undo()
    assert client.get(f"/api/projects/{project_id}").json() == before
    with Session(engine) as s:
        assert s.get(Outline, project_id).revision == 1
        chosen = s.execute(select(Image).where(Image.project_id == project_id, Image.selected))
        assert len(chosen.all()) == 1


def test_measure_uses_the_map_scale_directly():
    result = measure(drawing(), photo_scale=PhotoScale(0.05, 0.0762))
    assert result.scale.source == "map" and result.totals.area_m2 == 80.0
