"""API-24: reading drawings. The old test drawings are not on this computer, so the
drawings here are made with a right answer that is known."""

import io
import time
import zlib

import ezdxf
import numpy as np
import pytest
from PIL import Image
from shapely.geometry import Polygon

from app.drawings import process
from app.drawings.find import propose
from app.drawings.process import CannotRead, read_drawing
from app.drawings.words import length_in, pitch_in, scale_in
from app.engine import Outline, measure
from app.uploads import UploadRefused, make_working_image
from tests import files
from tests.made_drawings import dxf_roof, pdf_roof
from tests.roofs import GABLE, HIP, L_HIP, WING
from tests.test_api2 import upload
from tests.test_api21 import client, storage  # noqa: F401

ROOFS = {"gable": GABLE, "hip": HIP, "wing": WING, "l": L_HIP}


def found_in(data, kind="pdf", page=1) -> dict:
    if kind == "dxf":  # its picture is as large as the reader says; tested below
        lines = read_drawing(data, kind)
        return propose(lines, lines.width, lines.height)
    _, image = make_working_image(data, page)
    return propose(read_drawing(data, kind, page), image.width_px, image.height_px)


def areas(found) -> list[float]:
    """Square metres of the roof's faces, with the scale that was found."""
    m = found["scale"]["m_per_px"]
    at = {k: (p["x"], p["y"]) for k, p in found["corners"].items()}
    main = [f for f in found["faces"] if f["group"] == 1]
    return sorted(round(Polygon([at[c] for c in f["corners"]]).area * m * m, 1) for f in main)


def right(roof) -> list[float]:
    at = roof["corners"]
    return sorted(round(Polygon([at[c] for c in r]).area, 1) for r in roof["sections"].values())


# --- faces, scale and pitches are found ---------------------------------------------------------


@pytest.mark.parametrize("name", ROOFS)
@pytest.mark.parametrize("how", ["plain", "turned", "gaps"])
def test_faces_and_scale_of_a_pdf(name, how):
    more = {
        "plain": {},
        "turned": {"turn": 27, "dims": False},
        "gaps": {"gap": 0.3, "separate": False},
    }
    found = found_in(pdf_roof(ROOFS[name], pitch="6/12", **more[how]))
    assert areas(found) == pytest.approx(right(ROOFS[name]), rel=0.01, abs=0.15)
    assert found["scale"]["words"] == '1/8" = 1\'-0"' and found["scale"]["from"] == "words"
    main = [f for f in found["faces"] if f["group"] == 1]
    assert {f["pitch12"] for f in main} == {6} and {f["pitch_from"] for f in main} == {"face"}
    if how == "plain":
        assert found["dimensions"] == {"found": 2, "agree": 2} and found["warnings"] == []


@pytest.mark.parametrize("name", ROOFS)
def test_accepted_proposals_make_the_right_roof(name):
    """Faces and scale as they are, with a low side: the same numbers as drawn by hand."""
    found = found_in(pdf_roof(ROOFS[name], pitch="6/12"))
    main = [f for f in found["faces"] if f["group"] == 1]
    drawing = Outline(
        references=found["scale"]["references"],
        corners=found["corners"],
        sections=[
            {"id": f["id"], "corners": f["corners"], "pitch12": f["pitch12"], "downhill_deg": 0}
            for f in main
        ],
    )
    result = measure(drawing)
    assert result.scale.m_per_px == pytest.approx(found["scale"]["m_per_px"], rel=1e-4)
    assert result.totals.area_m2 == pytest.approx(ROOFS[name]["area"], rel=0.005)
    assert not [i for i in result.issues if i.code in ("near_corners", "overlap")]
    shared = [e for e in result.edges if len(e.sections) == 2]
    inner = {"gable": 1, "hip": 5, "wing": 4, "l": 8}[name]
    assert len(shared) == inner  # faces side by side use the same corners


def test_a_pitch_in_a_note_counts_for_all():
    found = found_in(pdf_roof(HIP, note="ALL PITCHES 7/12 U.N.O."))
    main = [f for f in found["faces"] if f["group"] == 1]
    assert {(f["pitch12"], f["pitch_from"]) for f in main} == {(7, "note")}
    nothing = found_in(pdf_roof(HIP))
    assert {f["pitch12"] for f in nothing["faces"]} == {None}  # 5/12/2024 is a date


@pytest.mark.parametrize("rotate", [90, 180, 270])
def test_a_page_that_is_turned(rotate):
    data = pdf_roof(WING, rotate=rotate, pitch="6/12")
    found = found_in(data)
    assert areas(found) == pytest.approx(right(WING), rel=0.01, abs=0.15)
    _, image = make_working_image(data)
    assert (image.width_px > image.height_px) == (rotate == 180)
    assert {f["pitch12"] for f in found["faces"] if f["group"] == 1} == {6}
    assert found["dimensions"] == {"found": 2, "agree": 2}
    # The corners lie on dark pixels of the picture.
    gray = np.asarray(Image.open(io.BytesIO(image.png)).convert("L"))
    main = {c for f in found["faces"] if f["group"] == 1 for c in f["corners"]}
    for name in main:
        x, y = round(found["corners"][name]["x"]), round(found["corners"][name]["y"])
        assert gray[y - 3 : y + 4, x - 3 : x + 4].min() < 128


# --- a scale is only a proposal ------------------------------------------------------------------


def test_a_page_printed_smaller_is_doubtful():
    found = found_in(pdf_roof(GABLE, printed=0.5))
    assert found["dimensions"] == {"found": 2, "agree": 0}
    [warning] = found["warnings"]
    assert warning["code"] == "scale_doubtful" and "0 of 2" in warning["message"]


def test_the_scale_from_the_dimensions_when_none_is_written():
    found = found_in(pdf_roof(WING, words=None, ratio=120))
    assert found["scale"]["from"] == "dimensions"
    assert areas(found) == pytest.approx(right(WING), rel=0.02, abs=0.2)
    none = found_in(pdf_roof(WING, words=None, dims=False))
    assert none["scale"] is None and len(none["faces"]) >= 4


@pytest.mark.parametrize(
    ("words", "ratio"),
    [
        ('SCALE: 1/8" = 1\'-0"', 96), ('1/4"=1\'', 48), ('3/16" = 1\'-0"', 64),
        ('1 1/2" = 1\'-0"', 8), ("1\u201d = 20\u2019", 240), ("Scale 1:100", 100), ("1 : 50", 50),
        ("1 inch = 10 feet", 120), ("SLOPE 1:12", None), ("5/12/2024", None), ("10:30", None),
        ("SCALE 1:12", 12),
    ],
)  # fmt: skip
def test_written_scales(words, ratio):
    got = scale_in(words)
    assert (got and got.ratio) == (ratio and pytest.approx(ratio))


def test_written_pitches_and_dimensions():
    for words, value in (
        ("6/12", 6), ("6:12", 6), ("PITCH 4.5 / 12", 4.5), ('8" / 12"', 8), ("7 in 12", 7),
        ("5/12/2024", None), ("30/12", None), ('1/8" = 1\'-0"', None), ("112/12", None),
        ("12-5/12-3", None),
    ):  # fmt: skip
        assert pitch_in(words) == value, words
    for words, metres in (
        ("32'-6\"", 9.906), ("32' 6 1/2\"", 9.9187), ("32'", 9.7536), ("18\"", 0.4572),
        ("10.00 m", 10), ("2500 mm", 2.5), ("Room 12", None), ("12", None),
    ):  # fmt: skip
        assert length_in(words) == (metres and pytest.approx(metres, abs=1e-3)), words


# --- DXF ------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ROOFS)
@pytest.mark.parametrize(("units", "per_unit"), [(6, 1.0), (2, 0.3048), (1, 0.0254), (4, 0.001)])
def test_a_dxf_in_its_own_units(name, units, per_unit):
    found = found_in(dxf_roof(ROOFS[name], units, per_unit, block=name == "wing"), "dxf")
    assert areas(found) == pytest.approx(right(ROOFS[name]), rel=0.005, abs=0.1)
    assert {f["pitch12"] for f in found["faces"]} == {6}
    assert found["scale"]["from"] == "units"


def test_a_dxf_without_units_has_no_scale():
    found = found_in(dxf_roof(GABLE, units=0), "dxf")
    assert found["scale"] is None and len(found["faces"]) == 2


def test_kinds_of_files():
    with pytest.raises(UploadRefused) as refused:
        make_working_image(b"AC1032" + b"\0" * 5000)
    assert refused.value.code == "dwg_file" and "DXF" in refused.value.message
    kind, image = make_working_image(dxf_roof(HIP))
    lines = read_drawing(dxf_roof(HIP), "dxf")
    assert kind == "dxf" and (image.width_px, image.height_px) == (lines.width, lines.height)
    with pytest.raises(UploadRefused) as refused:
        make_working_image(b"0\nSECTION\nnonsense" * 100)
    assert refused.value.code in ("damaged_file", "empty_drawing")


# --- Done when: hostile files ---------------------------------------------------------------------


def bomb(mega: int) -> bytes:
    """A small PDF whose page becomes many megabytes of drawing."""
    packed = zlib.compressobj(9)
    line = b"0 0 m 100 100 l S\n" * 60_000
    data = b"".join(packed.compress(line) for _ in range(mega)) + packed.flush()
    head = b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    head += b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    head += b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R>>endobj\n"
    head += b"4 0 obj<</Filter/FlateDecode/Length %d>>stream\n" % len(data)
    return head + data + b"\nendstream endobj\ntrailer<</Root 1 0 R>>\n%%EOF"


def nested_blocks() -> bytes:
    """Blocks in blocks: a small file that asks for ten thousand million lines."""
    document = ezdxf.new("R2010")
    last = None
    for depth in range(10):
        block = document.blocks.new(f"B{depth}")
        for i in range(10):
            if last is None:
                block.add_line((i, 0), (i, 1))
            else:
                block.add_blockref(last, (i, depth))
        last = f"B{depth}"
    document.modelspace().add_blockref(last, (0, 0))
    out = io.StringIO()
    document.write(out)
    return out.getvalue().encode()


@pytest.mark.parametrize(
    ("make", "kind"),
    [
        (lambda: bomb(80), "pdf"),
        (nested_blocks, "dxf"),
        (lambda: b"%PDF-1.7\n" + b"\0garbage" * 1000, "pdf"),
        (lambda: pdf_roof(HIP)[:700], "pdf"),
        (lambda: dxf_roof(HIP)[:-9000], "dxf"),
        (lambda: b"", "dxf"),
    ],
    ids=["bomb", "nested", "garbage", "cut pdf", "cut dxf", "empty"],
)
def test_a_hostile_file_ends_in_a_message(make, kind):
    start = time.perf_counter()
    try:
        read_drawing(make(), kind, seconds=12)
        assert kind == "dxf"  # a DXF that is cut short is repaired as far as it goes
    except CannotRead as error:
        assert error.code in ("damaged_file", "too_many_lines", "too_slow")
        assert "Set the scale and draw the roof yourself" in str(error)
    assert time.perf_counter() - start < 30


def test_a_reader_that_hangs_is_stopped(monkeypatch):
    with pytest.raises(CannotRead) as slow:
        read_drawing(pdf_roof(HIP), "pdf", seconds=0.05)
    assert slow.value.code == "too_slow"
    assert process.AT_ONCE.acquire(timeout=0) and process.AT_ONCE.acquire(timeout=0)
    process.AT_ONCE.release(2)


# --- through the API --------------------------------------------------------------------------


def test_from_the_upload_to_the_proposals(client, engine):  # noqa: F811
    project = upload(client, pdf_roof(HIP, pitch="6/12"), source_kind="drawing").json()
    url = f"/api/projects/{project['id']}"
    got = client.get(f"{url}/proposals").json()
    assert got["status"] == "found" and len([f for f in got["faces"] if f["group"] == 1]) == 4
    assert client.get(f"{url}/proposals").json() == got
    after = client.get(url).json()
    assert (after["revision"], after["outline"]) == (0, {})  # nothing was drawn


def test_scans_and_photos_have_no_proposals(client):  # noqa: F811
    scan = upload(client, files.picture("PNG", (1600, 1400))).json()["id"]
    assert client.get(f"/api/projects/{scan}/proposals").json()["status"] == "nothing"
    empty = upload(client, files.pdf(), source_kind="drawing").json()["id"]
    assert client.get(f"/api/projects/{empty}/proposals").json()["status"] == "nothing"


def test_a_dxf_is_uploaded_like_a_drawing(client):  # noqa: F811
    project = upload(client, dxf_roof(WING), source_kind="drawing")
    assert project.status_code == 201, project.text
    url = f"/api/projects/{project.json()['id']}"
    assert client.get(f"{url}/image").headers["content-type"] == "image/png"
    assert client.get(f"{url}/proposals").json()["scale"]["words"] == "units: metres"
    refused = upload(client, b"AC1027" + b"\0" * 9000)
    assert (refused.status_code, refused.json()["code"]) == (415, "dwg_file")
