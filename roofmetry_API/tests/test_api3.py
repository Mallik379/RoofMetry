"""API-3: serving, brightening and rating the image."""

import io
import uuid

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageFilter
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import imaging
from app.imaging import brighten, rate_quality
from app.main import create_app
from app.models import Company
from app.projects import create_project
from app.storage import LocalStorage
from tests import files


@pytest.fixture
def storage(tmp_path) -> LocalStorage:
    return LocalStorage(tmp_path / "data")


@pytest.fixture
def client(engine, storage, sign_in):
    yield sign_in(TestClient(create_app(engine, storage), raise_server_exceptions=False))
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))
        conn.execute(
            text("DELETE FROM companies WHERE id <> '00000000-0000-0000-0000-000000000001'")
        )


def png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.convert("RGB").save(out, format="PNG")
    return out.getvalue()


def half_dark_photo(width=800, height=600) -> bytes:
    """Left half in deep shadow, right half in sun; both with fine texture."""
    rng = np.random.default_rng(7)
    gray = np.empty((height, width), np.uint8)
    half = width // 2
    gray[:, :half] = rng.integers(5, 40, (height, half))
    gray[:, half:] = rng.integers(170, 225, (height, width - half))
    return png(Image.fromarray(gray))


def checkerboard(width=800, height=600, square=40) -> Image.Image:
    image = Image.new("L", (width, height), 0)
    for x in range(0, width, square):
        for y in range(0, height, square):
            if (x // square + y // square) % 2:
                image.paste(255, (x, y, x + square, y + square))
    return image


def gray_array(data: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(data)).convert("L"), dtype=float)


def upload(client, data: bytes, file_name="roof.png", **form):
    fields = {"name": "Lot 7", "source_kind": "photo", **{k: str(v) for k, v in form.items()}}
    response = client.post("/api/projects", data=fields, files={"file": (file_name, data)})
    assert response.status_code == 201, response.text
    return response.json()


def stored_names(storage) -> list[str]:
    return sorted(p.name for p in storage.root.rglob("*") if p.is_file())


# --- Done when: same width and height ------------------------------------------------


@pytest.mark.parametrize("size", [(800, 600), (1001, 777), (400, 4000), (6000, 403)])
def test_brightened_copy_has_exactly_the_same_size(size):
    data = files.picture("PNG", size=size, color=(30, 60, 20))
    out = Image.open(io.BytesIO(brighten(data)))
    assert out.size == size


def test_brightened_copy_served_has_the_same_size(client):
    body = upload(client, files.pdf(pages=1), "plan.pdf", source_kind="drawing")
    response = client.get(f"/api/projects/{body['id']}/image?version=brightened")
    assert response.status_code == 200
    served = Image.open(io.BytesIO(response.content))
    assert served.size == (body["image"]["width_px"], body["image"]["height_px"])


# --- Done when: dark half lighter, bright half not washed out --------------------------


def test_dark_half_is_lighter_and_bright_half_is_not_washed_out():
    before_data = half_dark_photo()
    before, after = gray_array(before_data), gray_array(brighten(before_data))
    dark_before, dark_after = before[:, :400], after[:, :400]
    bright_before, bright_after = before[:, 400:], after[:, 400:]

    # Visibly lighter in the shadow: the average rises by far more than a nudge.
    assert dark_after.mean() > dark_before.mean() + 30
    assert dark_after.mean() > 2 * dark_before.mean()
    # The bright half keeps its level and its detail, and hardly any pixel turns white.
    assert abs(bright_after.mean() - bright_before.mean()) < 15
    assert bright_after.std() >= bright_before.std()
    assert (bright_after >= 250).mean() < 0.01


def test_colours_survive_brightening():
    data = files.picture("PNG", size=(600, 600), color=(20, 60, 20))  # dark green
    r, g, b = Image.open(io.BytesIO(brighten(data))).convert("RGB").getpixel((300, 300))
    assert g > r and g > b  # still green, only lighter
    assert g > 60


# --- serving ---------------------------------------------------------------------------


def test_working_image_is_served_with_caching(client, storage):
    body = upload(client, files.picture("PNG", size=(800, 600)))
    response = client.get(f"/api/projects/{body['id']}/image")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "private, no-cache"
    etag = response.headers["etag"]
    [key] = [p for p in storage.root.rglob("working-1.png")]
    assert response.content == key.read_bytes()

    again = client.get(f"/api/projects/{body['id']}/image", headers={"If-None-Match": etag})
    assert again.status_code == 304
    assert again.content == b""
    assert client.get(f"/api/projects/{body['id']}/image?version=original").content == (
        response.content
    )


def test_brightened_copy_is_made_once_and_stored(client, storage, monkeypatch):
    body = upload(client, half_dark_photo())
    calls = []
    real = imaging.brighten

    def counting(data):
        calls.append(1)
        return real(data)

    monkeypatch.setattr("app.routes.projects.brighten", counting)
    assert not any("brightened" in n for n in stored_names(storage))

    first = client.get(f"/api/projects/{body['id']}/image?version=brightened")
    second = client.get(f"/api/projects/{body['id']}/image?version=brightened")
    assert first.status_code == second.status_code == 200
    assert first.content == second.content
    assert len(calls) == 1
    assert any(n.startswith("brightened-1") for n in stored_names(storage))
    assert first.headers["etag"] != client.get(f"/api/projects/{body['id']}/image").headers["etag"]


def test_brightening_never_changes_the_working_image_or_quality(client, storage):
    body = upload(client, half_dark_photo())
    working_before = client.get(f"/api/projects/{body['id']}/image").content
    client.get(f"/api/projects/{body['id']}/image?version=brightened")
    assert client.get(f"/api/projects/{body['id']}/image").content == working_before
    assert (
        client.get(f"/api/projects/{body['id']}").json()["image"]["quality"]
        == (body["image"]["quality"])
    )


def test_wrong_version_is_refused(client):
    body = upload(client, files.picture("PNG"))
    response = client.get(f"/api/projects/{body['id']}/image?version=sharper")
    assert response.status_code == 422 and response.json()["code"] == "invalid_request"


def test_image_of_unknown_or_other_company_project_is_404(client, engine):
    assert client.get(f"/api/projects/{uuid.uuid4()}/image").json()["code"] == ("project_not_found")
    with Session(engine) as s:
        other = Company(name="Other company")
        s.add(other)
        s.flush()
        theirs = create_project(s, other.id, "Their roof").id
        s.commit()
    response = client.get(f"/api/projects/{theirs}/image")
    assert response.status_code == 404 and response.json()["code"] == "project_not_found"


def test_project_without_image_is_404(client, engine):
    with Session(engine) as s:
        from app.models import DEFAULT_COMPANY_ID

        bare = create_project(s, DEFAULT_COMPANY_ID, "No image yet").id
        s.commit()
    response = client.get(f"/api/projects/{bare}/image")
    assert response.status_code == 404 and response.json()["code"] == "no_image"


def test_page_change_replaces_working_and_brightened_copies(client, storage):
    data = files.pdf_with_page_sizes((612, 792), (792, 612))
    body = upload(client, data, "plan.pdf", source_kind="drawing")
    old = client.get(f"/api/projects/{body['id']}/image?version=brightened")
    assert any(n.startswith("brightened-1") for n in stored_names(storage))

    changed = client.put(f"/api/projects/{body['id']}/page", json={"page": 2})
    assert changed.status_code == 200
    assert not any(n.startswith("brightened-1") for n in stored_names(storage))
    new = client.get(f"/api/projects/{body['id']}/image?version=brightened")
    assert new.headers["etag"] != old.headers["etag"]
    assert Image.open(io.BytesIO(new.content)).size == (2200, 1700)
    assert set(changed.json()["image"]["quality"]) == {"blur", "dark_share", "notes"}


# --- quality ---------------------------------------------------------------------------


def test_quality_of_a_sharp_clear_photo_has_no_notes():
    quality = rate_quality(png(checkerboard().point(lambda v: 60 + v * 0.7)))
    assert set(quality) == {"blur", "dark_share", "notes"}
    assert quality["blur"] < 0.6
    assert quality["dark_share"] == 0
    assert quality["notes"] == []


def test_blurred_photo_gets_a_note():
    quality = rate_quality(png(checkerboard().filter(ImageFilter.GaussianBlur(12))))
    assert quality["blur"] > 0.6
    assert quality["notes"] == ["This photo is blurred. Borders will be harder to place."]


def test_dark_share_counts_pixels_darker_than_28():
    gray = np.full((600, 800), 200, np.uint8)
    gray[:, :480] = 27  # 60 % darker than 28
    gray[:, 480:520] = 28  # exactly 28 is not dark
    quality = rate_quality(png(Image.fromarray(gray)))
    assert quality["dark_share"] == 0.6
    assert any("shadow" in note for note in quality["notes"])


def test_a_dark_drawing_gets_no_shadow_note():
    gray = np.full((600, 800), 10, np.uint8)
    quality = rate_quality(png(Image.fromarray(gray)), source_kind="drawing")
    assert quality["dark_share"] == 1.0
    assert not any("shadow" in note for note in quality["notes"])


def test_blur_is_measured_on_a_copy_at_most_1600_pixels(monkeypatch):
    seen = []
    real = imaging.blur_effect

    def spy(image):
        seen.append(image.shape)
        return real(image)

    monkeypatch.setattr(imaging, "blur_effect", spy)
    rate_quality(png(checkerboard(4000, 2000, square=100)))
    rate_quality(png(checkerboard(800, 600)))
    assert seen == [(800, 1600), (600, 800)]  # large ones reduced, small never enlarged


def test_notes_never_refuse_an_upload(client):
    blurred = png(checkerboard().filter(ImageFilter.GaussianBlur(12)))
    body = upload(client, blurred, "blurry.png")
    assert body["image"]["quality"]["notes"]


def test_quality_is_stored_on_upload(client):
    data = half_dark_photo()
    body = upload(client, data)
    assert body["image"]["quality"] == rate_quality(
        client.get(f"/api/projects/{body['id']}/image").content
    )
