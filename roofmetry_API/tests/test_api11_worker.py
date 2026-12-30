"""API-11: the worker that collects the photos."""

import logging
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.models import DEFAULT_COMPANY_ID, Image, Location
from app.projects import create_project
from app.storage import LocalStorage
from app.worker import Worker
from tests.fake_sources import FakeSource, county, kentucky
from tests.geophotos import CENTRE, building, geojson

API_DIR = Path(__file__).resolve().parents[1]
ADDRESS = "221 Secret Lane, Lexington KY"


@pytest.fixture
def storage(tmp_path) -> LocalStorage:
    return LocalStorage(tmp_path / "data")


@pytest.fixture(autouse=True)
def clean(engine):
    yield
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))


def new_location(engine, where=CENTRE, outline=True) -> uuid.UUID:
    with Session(engine) as s:
        project = create_project(s, DEFAULT_COMPANY_ID, "Address project")
        s.add(
            Location(
                project_id=project.id,
                label=ADDRESS,
                lon=where[0],
                lat=where[1],
                match="exact",
                geocoder="test",
                building=geojson(building()) if outline else None,
            )
        )
        s.commit()
        return project.id


def worker(engine, storage, sources, rough=None) -> Worker:
    sessions = sessionmaker(engine, expire_on_commit=False)
    return Worker(sessions, storage, sources, waits=(0,), rough=rough)


def location(engine, project_id) -> Location:
    with Session(engine) as s:
        return s.get(Location, project_id)


def images(engine, project_id) -> list[Image]:
    with Session(engine) as s:
        return list(
            s.execute(
                select(Image)
                .where(Image.project_id == project_id)
                .order_by(Image.captured_to.desc())
            ).scalars()
        )


def stored_photo_folders(storage, project_id) -> set[str]:
    folder = storage.root / str(project_id) / "photos"
    return {p.name for p in folder.iterdir()} if folder.exists() else set()


# --- collecting --------------------------------------------------------------------------


def test_every_source_and_every_year_is_collected_newest_first(engine, storage):
    pid = new_location(engine)
    sources = [kentucky(years=(2019, 2024, 2022)), county(years=(2023,))]
    assert worker(engine, storage, sources).work_one()
    loc = location(engine, pid)
    assert (loc.prep_status, loc.prep_step, loc.prep_error) == ("ready", "", None)
    found = images(engine, pid)
    assert [(i.provider, i.captured_to.year) for i in found] == [
        ("Fake state", 2024),
        ("Fake county", 2023),
        ("Fake state", 2022),
        ("Fake state", 2019),
    ]
    assert [i.selected for i in found] == [True, False, False, False]
    first = found[0]
    assert first.origin == "address" and first.source_kind == "photo"
    assert first.attribution == "Fake state imagery" and first.file_name == "Fake state 2024.png"
    assert first.m_per_px == 0.05 and (first.width_px, first.height_px) == (880, 720)
    assert first.source_m_per_px == pytest.approx(0.076, rel=0.01)
    assert found[1].source_m_per_px == pytest.approx(0.15 * np.cos(np.radians(38.05)), rel=0.01)
    assert {"blur", "dark_share", "notes"} <= set(first.quality)
    assert stored_photo_folders(storage, pid) == {str(i.id) for i in found}
    png = storage.get(f"{first.storage_key}/working-1.png")
    assert png.startswith(b"\x89PNG")


def test_at_most_six_photos_are_kept_the_newest(engine, storage):
    pid = new_location(engine)
    sources = [kentucky(years=tuple(range(2014, 2022))), county(years=(2013, 2025))]
    worker(engine, storage, sources).work_one()
    years = [i.captured_to.year for i in images(engine, pid)]
    assert years == [2025, 2021, 2020, 2019, 2018, 2017]
    fetched = [c for s in sources for c in s.calls if c.startswith("fetch")]
    assert len(fetched) == 6  # older photos are never downloaded


def test_a_source_that_does_not_cover_the_place_is_not_asked(engine, storage):
    pid = new_location(engine, where=(-74.5, 40.2))  # New Jersey
    sources = [kentucky(years=(2024,))]
    worker(engine, storage, sources).work_one()
    assert sources[0].calls == []
    assert location(engine, pid).prep_status == "ready"
    assert images(engine, pid) == []


def test_no_photo_anywhere_is_ready_without_an_image(engine, storage):
    pid = new_location(engine)
    worker(engine, storage, [kentucky(years=())]).work_one()
    loc = location(engine, pid)
    assert (loc.prep_status, loc.prep_error) == ("ready", None)
    assert images(engine, pid) == []


def test_a_source_that_is_down_is_tried_three_times(engine, storage):
    pid = new_location(engine)
    flaky = kentucky(years=(2024,), fail_list=2, fail_fetch=2)
    worker(engine, storage, [flaky]).work_one()
    assert flaky.calls == ["list"] * 3 + ["fetch 2024"] * 3
    assert location(engine, pid).prep_status == "ready"
    assert len(images(engine, pid)) == 1


def test_one_source_down_and_another_working_continues_with_a_note(engine, storage):
    pid = new_location(engine)
    down = kentucky(years=(2024,), always_down=True)
    worker(engine, storage, [down, county(years=(2023,))]).work_one()
    assert down.calls == ["list"] * 3
    loc = location(engine, pid)
    assert loc.prep_status == "ready"
    assert "Fake state" in loc.prep_error and "did not answer" in loc.prep_error
    assert [i.provider for i in images(engine, pid)] == ["Fake county"]


def test_a_rough_photo_is_kept_but_never_picked_while_the_sources_are_down(engine, storage):
    pid = new_location(engine)
    down = kentucky(years=(2024,), always_down=True)
    worker(engine, storage, [down], rough=county(years=(2025,))).work_one()
    loc = location(engine, pid)
    assert loc.prep_status == "ready" and "Only a rough national photo" in loc.prep_error
    [photo] = images(engine, pid)
    assert not photo.selected and photo.rating["usable"] is False
    assert photo.rating["reasons"][0] == "rough"
    assert (photo.captured_from, photo.captured_to) == (None, None)  # not known: not claimed


def test_the_rough_source_is_not_asked_when_there_is_a_good_photo(engine, storage):
    rough = county(years=(2025,))
    new_location(engine)
    worker(engine, storage, [kentucky(years=(2024,))], rough=rough).work_one()
    assert rough.calls == []


def test_a_place_without_a_good_photo_gets_the_rough_one_last(engine, storage):
    pid = new_location(engine)
    worker(engine, storage, [kentucky()], rough=county(years=(2025,))).work_one()
    loc = location(engine, pid)
    assert loc.prep_status == "ready"
    assert "no detailed aerial photo of this place" in loc.prep_error
    assert "not answering" not in loc.prep_error
    [photo] = images(engine, pid)
    assert not photo.selected and photo.rating["usable"] is False
    assert photo.rating["reasons"][:2] == ["rough", "no_better_here"]


def test_the_last_choice_down_is_not_called_no_photo(engine, storage):
    pid = new_location(engine)
    worker(engine, storage, [kentucky()], rough=county(always_down=True)).work_one()
    assert location(engine, pid).prep_status == "failed"
    pid = new_location(engine)
    worker(engine, storage, [kentucky()], rough=county()).work_one()  # nothing anywhere
    loc = location(engine, pid)
    assert (loc.prep_status, loc.prep_error, images(engine, pid)) == ("ready", None, [])


def test_the_rough_source_down_too_fails(engine, storage):
    pid = new_location(engine)
    down = kentucky(always_down=True)
    worker(engine, storage, [down], rough=county(always_down=True)).work_one()
    assert location(engine, pid).prep_status == "failed"


def test_every_source_down_fails_and_never_says_no_photo(engine, storage):
    pid = new_location(engine)
    worker(engine, storage, [kentucky(years=(2024,), always_down=True)]).work_one()
    loc = location(engine, pid)
    assert loc.prep_status == "failed"
    assert "could not be reached" in loc.prep_error and "Try again later" in loc.prep_error
    assert images(engine, pid) == []


def test_a_project_without_a_building_outline_gets_photos_around_the_point(engine, storage):
    pid = new_location(engine, outline=False)
    worker(engine, storage, [kentucky(years=(2024,))]).work_one()
    [image] = images(engine, pid)
    assert (image.width_px, image.height_px) == (1080, 1080)


def test_nothing_waiting_means_no_work(engine, storage):
    assert worker(engine, storage, [kentucky(years=(2024,))]).work_one() is False


def test_a_ready_project_is_not_claimed_again(engine, storage):
    pid = new_location(engine)
    w = worker(engine, storage, [kentucky(years=(2024,))])
    assert w.work_one() is True
    assert w.work_one() is False
    assert len(images(engine, pid)) == 1


def test_a_project_left_running_for_10_minutes_is_claimed_again(engine, storage):
    pid = new_location(engine)
    with engine.begin() as conn:
        conn.execute(
            update(Location)
            .where(Location.project_id == pid)
            .values(
                prep_status="running",
                prep_attempts=1,
                prep_changed_at=text("now() - interval '9 minutes'"),
            )
        )
    w = worker(engine, storage, [kentucky(years=(2024,))])
    assert w.work_one() is False  # 9 minutes: maybe still working
    with engine.begin() as conn:
        conn.execute(
            update(Location)
            .where(Location.project_id == pid)
            .values(prep_changed_at=text("now() - interval '11 minutes'"))
        )
    assert w.work_one() is True
    loc = location(engine, pid)
    assert (loc.prep_status, loc.prep_attempts) == ("ready", 2)


def test_a_slow_worker_whose_project_was_taken_over_stores_nothing(engine, storage):
    """Worker A is so slow that its project is claimed again by worker B. A must not add
    a second set of photos when it finally finishes."""
    pid = new_location(engine)

    class TakenOver(FakeSource):
        def fetch(self, found, grid):
            if not getattr(self, "done", False):
                self.done = True
                # While A downloads, the project goes stale and B prepares it fully.
                with engine.begin() as conn:
                    conn.execute(
                        update(Location)
                        .where(Location.project_id == pid)
                        .values(prep_changed_at=text("now() - interval '11 minutes'"))
                    )
                worker(engine, storage, [kentucky(years=(2024,))]).work_one()
            return super().fetch(found, grid)

    slow = TakenOver(name="Slow", attribution="Slow", years=(2024,))
    worker(engine, storage, [slow]).work_one()
    found = images(engine, pid)
    assert [i.provider for i in found] == ["Fake state"]  # only B's photo
    assert location(engine, pid).prep_status == "ready"


def test_the_address_appears_in_no_log_line(engine, storage, caplog):
    new_location(engine)
    with caplog.at_level(logging.DEBUG):
        worker(
            engine,
            storage,
            [kentucky(years=(2024,), fail_list=1), county(years=(2023,), always_down=True)],
        ).work_one()
    assert caplog.records
    for record in caplog.records:
        line = record.getMessage()
        assert "Secret Lane" not in line and "221" not in line
        assert str(CENTRE[0]) not in line and str(CENTRE[1]) not in line


# --- Done when: stopping in the middle and starting again ------------------------------


def run_worker(test_db_url: str, storage_dir: Path, marker: Path | None) -> subprocess.Popen:
    env = os.environ | {"DATABASE_URL": test_db_url, "STORAGE_DIR": str(storage_dir)}
    env.pop("FAKE_SLOW_MARKER", None)
    if marker:
        env["FAKE_SLOW_MARKER"] = str(marker)
    return subprocess.Popen(
        [sys.executable, "-m", "app.worker", "--once", "--sources", "tests.fake_sources:SOURCES"],
        cwd=API_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


def kill_tree(process: subprocess.Popen) -> None:
    """Stop the worker hard, like a crash. On Windows the venv's python.exe is a launcher
    that starts the real interpreter as a child, so the whole tree is killed."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, check=False
        )
    else:
        process.kill()
    process.wait(timeout=20)


def alive(pid: int) -> bool:
    if sys.platform == "win32":
        for _ in range(50):  # the system may need a moment to remove it
            listed = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True,
                text=True,
                check=False,
            ).stdout
            if str(pid) not in listed:
                return False
            time.sleep(0.1)
        return True
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_stopping_the_worker_in_the_middle_and_starting_again_finishes_once(
    engine, migrated_url, tmp_path
):
    pid = new_location(engine)
    storage_dir = tmp_path / "data"
    marker = tmp_path / "in-the-middle"

    # 1. Start the real worker; kill it hard in the middle of collecting the photos,
    #    after one photo was downloaded and drawn and while the second is coming.
    first = run_worker(migrated_url, storage_dir, marker)
    deadline = time.monotonic() + 60
    while not marker.exists() and time.monotonic() < deadline and first.poll() is None:
        time.sleep(0.05)
    assert marker.exists(), first.communicate()[0].decode(errors="replace")
    real_worker = int(marker.read_text(encoding="utf-8"))
    kill_tree(first)
    assert not alive(real_worker), "the worker itself must be stopped, not only its launcher"

    loc = location(engine, pid)
    assert (loc.prep_status, loc.prep_step) == ("running", "photos")
    assert images(engine, pid) == []  # nothing half-stored

    # 2. Ten minutes later another worker start claims it again and finishes it.
    with engine.begin() as conn:
        conn.execute(
            update(Location)
            .where(Location.project_id == pid)
            .values(prep_changed_at=text("now() - interval '11 minutes'"))
        )
    second = run_worker(migrated_url, storage_dir, marker=None)
    output = second.communicate(timeout=120)[0].decode(errors="replace")
    assert second.returncode == 0, output

    loc = location(engine, pid)
    assert (loc.prep_status, loc.prep_step, loc.prep_attempts) == ("ready", "", 2)
    found = images(engine, pid)
    assert [(i.provider, i.captured_to.year) for i in found] == [
        ("Fake state", 2024),
        ("Fake county", 2023),
        ("Fake state", 2022),
        ("Fake state", 2019),
    ]  # each photo once
    assert sum(i.selected for i in found) == 1
    storage = LocalStorage(storage_dir)
    assert stored_photo_folders(storage, pid) == {str(i.id) for i in found}  # no leftovers
    assert "Secret Lane" not in output  # the worker's own log lines

    # 3. Starting it once more changes nothing.
    third = run_worker(migrated_url, storage_dir, marker=None)
    third.communicate(timeout=120)
    assert len(images(engine, pid)) == 4
    assert location(engine, pid).prep_attempts == 2
