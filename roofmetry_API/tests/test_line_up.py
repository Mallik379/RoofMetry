"""API-12 and API-13: the drawing is moved on a photo only when the right place is clear."""

import numpy as np
import pytest

from app import worker as worker_module
from app.rating import MIN_MATCH, find_shift, realign
from tests.test_api13 import client, good_kentucky, new_project, prepare  # noqa: F401

M = 0.05
ROOF = [np.array([[200, 200], [440, 200], [440, 360], [200, 360]], float)]


def photo(*places, light=(170,)) -> np.ndarray:
    """A plain surface of the roof's shape at each place, with the grain of a real photo."""
    picture = np.full((560, 640), 90.0, np.float32)
    for (right, down), bright in zip(places, light, strict=True):
        x, y = ROOF[0][0] + (right, down)
        picture[int(y) : int(y) + 160, int(x) : int(x) + 240] += bright - 90
    grain = np.random.default_rng(5).normal(0, 8, picture.shape)
    return (picture + grain).clip(0, 255).astype(np.uint8)


def test_one_clear_place_is_used():
    shift, match = find_shift(photo((30, -20)), ROOF, M, M)
    assert shift == pytest.approx((30, -20), abs=2) and match > 2


@pytest.mark.parametrize("other", [(-40, 30), (30, 30), (45, -20)])
def test_two_places_that_fit_equally_well_give_no_match(other):
    """A shadow beside the roof has the same shape as the roof."""
    _, match = find_shift(photo((30, -20), other, light=(170, 170)), ROOF, M, M)
    assert match <= 1.0 < MIN_MATCH


def test_a_weak_copy_of_the_whole_roof_is_a_doubt_too():
    """Strong and weak lines count nearly the same, so the careful answer is: not clear."""
    _, match = find_shift(photo((-40, 30), (30, -20), light=(110, 170)), ROOF, M, M)
    assert match <= 1.0


@pytest.mark.parametrize("far", [20, 30, 45])
def test_a_shadow_along_two_sides_does_not_hide_the_roof(far):
    picture = photo((30, -20)).astype(int)
    x, y = 230, 180  # the roof's corner at the top left; the shadow falls down and right
    dark = np.zeros(picture.shape, bool)
    dark[y + far : y + 160 + far, x + far : x + 240 + far] = True
    dark[y : y + 160, x : x + 240] = False
    picture[dark] -= 55
    shift, match = find_shift(picture.clip(0, 255).astype(np.uint8), ROOF, M, M)
    assert shift == pytest.approx((30, -20), abs=2) and match >= MIN_MATCH


def test_without_a_clear_place_the_one_of_a_right_outline_stays():
    before = {"shift_px": [12, 8], "match": 1.9, "reasons": ["old"]}
    unclear = photo((30, -20), (-40, 30), light=(170, 170))
    assert realign(before, unclear, ROOF, M, M, True) == before
    after = realign(before, unclear, ROOF, M, M, False)  # the outline was wrong: so was its place
    assert after["shift_px"] == [0, 0] and after["reasons"] == ["old", "not_aligned"]
    clear = realign(before, photo((30, -20)), ROOF, M, M, True)
    assert clear["shift_px"] == pytest.approx([30, -20], abs=2) and clear["reasons"] == ["old"]


def test_photos_are_laid_on_the_faces_also_when_the_outline_was_right(
    client,  # noqa: F811
    engine,
    tmp_path,
    monkeypatch,
):
    seen = []

    def spy(rating, gray, rings, m, source, right):
        seen.append((len(rings), right))
        return rating | {"shift_px": [7, -4]}

    monkeypatch.setattr(worker_module, "realign", spy)
    project_id = new_project(engine)
    prepare(engine, tmp_path, good_kentucky())
    [image] = client.get(f"/api/projects/{project_id}").json()["images"]
    assert seen == [(2, True)] and image["rating"]["shift_px"] == [7, -4]
