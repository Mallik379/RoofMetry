"""API-2: projects and upload."""

import io
import uuid

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import Company, Outline, Project
from app.models import Image as ImageRow
from app.projects import create_project, save_outline
from app.storage import LocalStorage
from app.uploads import MAX_BYTES, sha256
from tests import files


@pytest.fixture
def storage(tmp_path) -> LocalStorage:
    return LocalStorage(tmp_path / "data")


@pytest.fixture
def client(engine, storage, sign_in):
    yield sign_in(TestClient(create_app(engine, storage), raise_server_exceptions=False))
    with engine.begin() as conn:  # every test starts with no projects
        conn.execute(text("DELETE FROM projects"))
        conn.execute(
            text("DELETE FROM companies WHERE id <> '00000000-0000-0000-0000-000000000001'")
        )


def upload(client, data: bytes, file_name="roof.png", **form):
    fields = {"name": "Lot 7", "source_kind": "photo", **{k: str(v) for k, v in form.items()}}
    return client.post("/api/projects", data=fields, files={"file": (file_name, data)})


def stored_files(storage: LocalStorage) -> list[str]:
    if not storage.root.exists():
        return []
    return sorted(
        p.relative_to(storage.root).as_posix() for p in storage.root.rglob("*") if p.is_file()
    )


def count(engine, table: str) -> int:
    with engine.connect() as conn:
        return conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


def nothing_stored(engine, storage) -> bool:
    return (
        count(engine, "projects") == 0
        and count(engine, "images") == 0
        and count(engine, "outlines") == 0
        and stored_files(storage) == []
    )


def working_image(storage, project_id: str) -> Image.Image:
    [key] = [k for k in stored_files(storage) if k.startswith(project_id) and "/working-" in k]
    return Image.open(io.BytesIO(storage.get(key)))


# --- Done when: each file type ------------------------------------------------------


@pytest.mark.parametrize(
    ("fmt", "file_name"),
    [("PNG", "a.png"), ("JPEG", "a.jpg"), ("WEBP", "a.webp"), ("TIFF", "a.tif")],
)
def test_each_picture_type_is_accepted(client, storage, fmt, file_name):
    data = files.picture(fmt, size=(800, 600))
    response = upload(client, data, file_name)
    assert response.status_code == 201, response.text
    body = response.json()
    quality = body["image"].pop("quality")  # filled in by API-3
    assert body["image"] == {
        "source_kind": "photo",
        "file_name": file_name,
        "page": 1,
        "page_count": 1,
        "width_px": 800,
        "height_px": 600,
    }
    assert set(quality) == {"blur", "dark_share", "notes"}
    assert 0 <= quality["blur"] <= 1 and 0 <= quality["dark_share"] <= 1
    assert (body["revision"], body["outline"], body["result"]) == (0, {}, {})
    project_id = body["id"]
    keys = stored_files(storage)
    [image_folder] = {k.rsplit("/", 1)[0] for k in keys}
    assert image_folder.startswith(project_id + "/")
    assert sorted(k.rsplit("/", 1)[1] for k in keys) == ["original", "working-1.png"]
    # The original is kept unchanged; the working image is an RGB PNG.
    assert storage.get(f"{image_folder}/original") == data
    working = working_image(storage, project_id)
    assert (working.format, working.mode, working.size) == ("PNG", "RGB", (800, 600))


def test_pdf_is_accepted_and_rendered_at_200_dpi(client, storage):
    response = upload(client, files.pdf(pages=3), "plan.pdf", source_kind="drawing")
    assert response.status_code == 201, response.text
    image = response.json()["image"]
    # A letter page, 8.5 × 11 inches, at 200 dpi.
    assert (image["width_px"], image["height_px"]) == (1700, 2200)
    assert (image["page"], image["page_count"], image["source_kind"]) == (1, 3, "drawing")
    assert working_image(storage, response.json()["id"]).size == (1700, 2200)


def test_pdf_page_can_be_chosen_at_upload(client):
    data = files.pdf_with_page_sizes((612, 792), (792, 612))
    image = upload(client, data, "plan.pdf", page=2).json()["image"]
    assert (image["page"], image["width_px"], image["height_px"]) == (2, 2200, 1700)


def test_type_is_decided_by_content_not_name(client):
    response = upload(client, files.picture("JPEG"), "really-a-jpeg.pdf")
    assert response.status_code == 201
    assert response.json()["image"]["file_name"] == "really-a-jpeg.pdf"


# --- Done when: a sideways phone photo ----------------------------------------------


def test_sideways_phone_photo_is_turned_upright(client, storage):
    # Stored 800 × 600 with EXIF "turn 90° clockwise to view" (orientation 6).
    response = upload(client, files.marked_photo((800, 600), orientation=6), "phone.jpg")
    assert response.status_code == 201
    image = response.json()["image"]
    assert (image["width_px"], image["height_px"]) == (600, 800)
    working = working_image(storage, response.json()["id"]).convert("RGB")
    # The red corner was top-left in the stored pixels; upright it is top-right.
    r, g, b = working.getpixel((600 - 20, 20))
    assert r > 200 and g < 60 and b < 60
    r, g, b = working.getpixel((20, 20))
    assert r > 200 and g > 200 and b > 200


def test_upright_photo_stays_as_it_is(client, storage):
    response = upload(client, files.marked_photo((800, 600)), "upright.jpg")
    working = working_image(storage, response.json()["id"]).convert("RGB")
    assert working.size == (800, 600)
    assert working.getpixel((20, 20))[0] > 200 and working.getpixel((20, 20))[1] < 60


# --- Done when: a locked PDF, a damaged file, a renamed text file, a missing page ----


def assert_refused(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"code", "message"} and body["code"] == code
    return body["message"]


def test_locked_pdf_is_refused(client, engine, storage):
    response = upload(client, files.pdf(password="secret"), "locked.pdf")
    assert "password" in assert_refused(response, 422, "locked_pdf")
    assert nothing_stored(engine, storage)


@pytest.mark.parametrize(
    ("data", "file_name"),
    [
        (files.picture("PNG")[:200], "cut.png"),  # header fine, data cut off
        (files.picture("JPEG")[:300], "cut.jpg"),
        (b"%PDF-1.4\nthis is not really a pdf", "broken.pdf"),
        (files.pdf()[:150], "cut.pdf"),
    ],
)
def test_damaged_file_is_refused(client, engine, storage, data, file_name):
    assert_refused(upload(client, data, file_name), 422, "damaged_file")
    assert nothing_stored(engine, storage)


@pytest.mark.parametrize("file_name", ["notes.png", "notes.pdf", "notes.jpg"])
def test_renamed_text_file_is_refused(client, engine, storage, file_name):
    response = upload(client, b"Just some text, not a picture.\n" * 20, file_name)
    assert "PDF, PNG, JPEG, WebP, TIFF or DXF" in assert_refused(response, 415, "unsupported_file")
    assert nothing_stored(engine, storage)


def test_page_that_does_not_exist_is_refused(client, engine, storage):
    response = upload(client, files.pdf(pages=2), "plan.pdf", page=3)
    assert "2 pages" in assert_refused(response, 422, "page_not_found")
    assert nothing_stored(engine, storage)


def test_page_2_of_an_image_does_not_exist(client, engine, storage):
    assert_refused(upload(client, files.picture("PNG"), page=2), 422, "page_not_found")
    assert nothing_stored(engine, storage)


# --- limits -------------------------------------------------------------------------


def test_file_over_40_mb_is_refused(client, engine, storage):
    data = files.picture("PNG") + b"\0" * (MAX_BYTES + 1)
    assert_refused(upload(client, data), 413, "file_too_large")
    assert nothing_stored(engine, storage)


def test_over_100_megapixels_is_refused(client, engine, storage):
    data = files.picture("PNG", size=(10_001, 10_001), mode="1", color=1)
    assert len(data) < MAX_BYTES
    assert_refused(upload(client, data), 413, "too_many_pixels")
    assert nothing_stored(engine, storage)


def test_short_side_under_400_pixels_is_refused(client, engine, storage):
    message = assert_refused(
        upload(client, files.picture("PNG", size=(1000, 399))), 422, "image_too_small"
    )
    assert "400" in message
    assert nothing_stored(engine, storage)


def test_exactly_400_pixels_is_fine(client):
    assert upload(client, files.picture("PNG", size=(400, 400))).status_code == 201


def test_long_side_is_reduced_to_6000(client, storage):
    response = upload(client, files.picture("PNG", size=(8000, 2000), mode="L", color=128))
    image = response.json()["image"]
    assert (image["width_px"], image["height_px"]) == (6000, 1500)
    assert working_image(storage, response.json()["id"]).size == (6000, 1500)


def test_large_pdf_page_fits_within_6000(client):
    # A 60 × 40 inch sheet would be 12,000 × 8,000 pixels at 200 dpi.
    data = files.pdf(size_pt=(60 * 72, 40 * 72))
    image = upload(client, data, "big.pdf").json()["image"]
    assert (image["width_px"], image["height_px"]) == (6000, 4000)


def test_transparent_png_becomes_rgb_on_white(client, storage):
    data = files.picture("PNG", size=(500, 500), mode="RGBA", color=(0, 0, 0, 0))
    response = upload(client, data)
    working = working_image(storage, response.json()["id"])
    assert working.mode == "RGB"
    assert working.getpixel((10, 10)) == (255, 255, 255)


def test_empty_file_is_refused(client):
    assert_refused(upload(client, b""), 422, "empty_file")


@pytest.mark.parametrize(
    "form",
    [{"source_kind": "scan"}, {"display_units": "yd"}, {"name": ""}, {"page": 0}],
)
def test_wrong_form_values_are_refused(client, engine, storage, form):
    assert_refused(upload(client, files.picture("PNG"), **form), 422, "invalid_request")
    assert nothing_stored(engine, storage)


def test_missing_file_is_refused(client):
    response = client.post("/api/projects", data={"name": "x", "source_kind": "photo"})
    assert "'file'" in assert_refused(response, 422, "invalid_request")


def test_stored_facts(client, engine):
    data = files.picture("PNG")
    body = upload(
        client,
        data,
        "C:\\Users\\me\\roof.png",
        name="Smith house",
        address="1 Main St",
        display_units="m",
        source_kind="drawing",
    ).json()
    assert (body["name"], body["address"], body["display_units"], body["status"]) == (
        "Smith house",
        "1 Main St",
        "m",
        "draft",
    )
    with Session(engine) as s:
        image = s.execute(select(ImageRow)).scalar_one()
        assert image.sha256 == sha256(data)
        assert image.file_name == "roof.png"  # folders the browser sent are dropped
        assert image.storage_key == f"{body['id']}/{image.id}"
        assert (image.origin, image.selected) == ("upload", True)


# --- Done when: a failed upload leaves no rows and no files ---------------------------


def test_failure_while_storing_files_leaves_nothing(client, engine, storage, monkeypatch):
    real_put = LocalStorage.put
    calls = []

    def put_then_fail(self, key, data):
        calls.append(key)
        if len(calls) == 2:  # the original is written, then the disk "fails"
            raise OSError("disk full")
        real_put(self, key, data)

    monkeypatch.setattr(LocalStorage, "put", put_then_fail)
    response = upload(client, files.picture("PNG"))
    assert_refused(response, 500, "internal_error")
    assert len(calls) == 2
    assert nothing_stored(engine, storage)


def test_failure_when_saving_to_the_database_leaves_nothing(client, engine, storage, monkeypatch):
    def commit_fails(self):
        raise RuntimeError("database went away")

    monkeypatch.setattr(Session, "commit", commit_fails)
    response = upload(client, files.picture("PNG"))
    monkeypatch.undo()
    assert_refused(response, 500, "internal_error")
    assert nothing_stored(engine, storage)


# --- Done when: deleting a project deletes its files ----------------------------------


def test_deleting_a_project_deletes_its_files_and_rows(client, engine, storage):
    keep = upload(client, files.picture("PNG"), name="Keep").json()["id"]
    gone = upload(client, files.pdf(pages=2), "plan.pdf", name="Gone").json()["id"]
    assert any(k.startswith(gone) for k in stored_files(storage))

    response = client.delete(f"/api/projects/{gone}")
    assert response.status_code == 204
    assert not any(k.startswith(gone) for k in stored_files(storage))
    assert not (storage.root / gone).exists()
    assert any(k.startswith(keep) for k in stored_files(storage))
    with Session(engine) as s:
        assert s.get(Project, uuid.UUID(gone)) is None
        assert (
            s.execute(
                select(func.count())
                .select_from(ImageRow)
                .where(ImageRow.project_id == uuid.UUID(gone))
            ).scalar_one()
            == 0
        )
        assert s.get(Outline, uuid.UUID(gone)) is None
    assert_refused(client.get(f"/api/projects/{gone}"), 404, "project_not_found")


def test_deleting_an_unknown_project_is_404(client):
    assert_refused(client.delete(f"/api/projects/{uuid.uuid4()}"), 404, "project_not_found")


# --- list and open ---------------------------------------------------------------------


def test_open_a_project(client):
    created = upload(client, files.picture("PNG")).json()
    opened = client.get(f"/api/projects/{created['id']}")
    assert opened.status_code == 200
    assert opened.json() == created


def test_list_shows_last_changed_first_without_outline(client):
    first = upload(client, files.picture("PNG"), name="First").json()["id"]
    second = upload(client, files.picture("PNG"), name="Second").json()["id"]
    listed = client.get("/api/projects").json()
    assert [p["id"] for p in listed] == [second, first]
    assert "outline" not in listed[0] and "result" not in listed[0]
    assert listed[0]["area_m2"] is None
    assert listed[0]["image"]["width_px"] == 800


def test_list_shows_the_area_once_measured(client, engine):
    project_id = upload(client, files.picture("PNG")).json()["id"]
    with Session(engine) as s:
        save_outline(s, uuid.UUID(project_id), 0, {"corners": {}}, {"totals": {"area_m2": 89.44}})
        s.commit()
    [listed] = client.get("/api/projects").json()
    assert (listed["area_m2"], listed["revision"]) == (89.44, 1)


def test_other_companys_project_is_404(client, engine):
    with Session(engine) as s:
        other = Company(name="Other company")
        s.add(other)
        s.flush()
        theirs = create_project(s, other.id, "Their roof").id
        s.commit()
    assert_refused(client.get(f"/api/projects/{theirs}"), 404, "project_not_found")
    assert_refused(client.delete(f"/api/projects/{theirs}"), 404, "project_not_found")
    assert_refused(
        client.put(f"/api/projects/{theirs}/page", json={"page": 2}), 404, "project_not_found"
    )
    assert client.get("/api/projects").json() == []
    with Session(engine) as s:
        assert s.get(Project, theirs) is not None  # still there


def test_bad_project_id_is_invalid_request(client):
    assert_refused(client.get("/api/projects/not-a-uuid"), 422, "invalid_request")


# --- PUT .../page ------------------------------------------------------------------------


def test_another_pdf_page_is_rendered(client, storage):
    data = files.pdf_with_page_sizes((612, 792), (792, 612), (612, 792))
    created = upload(client, data, "plan.pdf").json()
    project_id = created["id"]

    response = client.put(f"/api/projects/{project_id}/page", json={"page": 2})
    assert response.status_code == 200, response.text
    image = response.json()["image"]
    assert (image["page"], image["page_count"], image["width_px"], image["height_px"]) == (
        2,
        3,
        2200,
        1700,
    )
    assert response.json()["updated_at"] > created["updated_at"]
    names = sorted(k.rsplit("/", 1)[1] for k in stored_files(storage))
    assert names == ["original", "working-2.png"]  # the old working image is removed
    assert working_image(storage, project_id).size == (2200, 1700)


def test_same_page_again_changes_nothing(client):
    project_id = upload(client, files.pdf(pages=2), "plan.pdf").json()["id"]
    response = client.put(f"/api/projects/{project_id}/page", json={"page": 1})
    assert response.status_code == 200 and response.json()["image"]["page"] == 1


def test_another_page_that_does_not_exist(client, storage):
    project_id = upload(client, files.pdf(pages=2), "plan.pdf").json()["id"]
    before = stored_files(storage)
    response = client.put(f"/api/projects/{project_id}/page", json={"page": 5})
    assert "2 pages" in assert_refused(response, 422, "page_not_found")
    assert stored_files(storage) == before
    assert client.get(f"/api/projects/{project_id}").json()["image"]["page"] == 1


def test_page_change_is_refused_once_something_is_drawn(client, engine, storage):
    project_id = upload(client, files.pdf(pages=2), "plan.pdf").json()["id"]
    with Session(engine) as s:
        save_outline(s, uuid.UUID(project_id), 0, {"corners": {"c1": {"x": 1, "y": 1}}}, {})
        s.commit()
    before = stored_files(storage)
    response = client.put(f"/api/projects/{project_id}/page", json={"page": 2})
    assert_refused(response, 409, "already_drawn")
    assert stored_files(storage) == before
    assert client.get(f"/api/projects/{project_id}").json()["image"]["page"] == 1


def test_page_change_of_an_image_is_refused(client):
    project_id = upload(client, files.picture("PNG")).json()["id"]
    assert_refused(
        client.put(f"/api/projects/{project_id}/page", json={"page": 2}), 409, "not_a_pdf"
    )


def test_page_must_be_a_positive_number(client):
    project_id = upload(client, files.pdf(pages=2), "plan.pdf").json()["id"]
    assert_refused(
        client.put(f"/api/projects/{project_id}/page", json={"page": 0}), 422, "invalid_request"
    )
