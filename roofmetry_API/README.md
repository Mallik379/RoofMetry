# Roofmetry API

The backend: FastAPI and PostgreSQL. The plan is in `../docs/prompts/`.

## Run it

    uv sync
    uv run alembic upgrade head
    uv run uvicorn app.main:app --reload

Before the first `alembic upgrade head`, run `../roofmetry_db/app_login.sql` once per PostgreSQL
server as the user `postgres` (for example in pgAdmin), with a password of your own. It makes
the login `roof_app` for the protection between companies (DB-14); the tests need it too.

Copy `.env.example` to `.env` first and fill in the password. `ENVIRONMENT=development` lets
the sign-in work without HTTPS on your own computer; leave it out on a server.

Then open http://localhost:8000/docs. Every endpoint needs a signed-in user: run
`POST /api/auth/signup` there once (later `/login`), and the page stays signed in. Tests: `uv run pytest`.

## The shadow and hidden-edge check (API-7)

On photos, the server looks along every drawn edge for a visible border:

- `shadow`: the strip around the edge is mostly very dark.
- `no_clear_line`: much of the edge shows no brightness step across it, for example where
  trees cover the border.

An unclear edge must be reviewed, as `confirmed` or `estimated`, before the roof can be
confirmed. The check only flags edges. It never moves a corner. Drawings are never checked.

**What it cannot do.** The edge of a shadow is also a clear line. A border placed on a
shadow's edge by mistake looks clear to the check and is **not flagged**. A clear result
means "a line is visible here", not "the border is right". The check is not proof that
an edge is correct; the person drawing is responsible for that.

The limits are in `app/engine/edge_check.py`. They are starting values that nobody has
tested on real photos. To see both measures for every edge of a project:

    uv run python scripts/edge_check.py <project id>

## Address search (API-10)

Address search and building outlines need an index of the newest Overture Maps release.
Build it once, then **every month**, because Overture removes old releases:

    uv run python -m app.overture_index

To see whether the live map services answer (the automated tests never use the internet):

    uv run python scripts/check_sources.py "200 E Main St, Lexington, KY"

## Aerial photos (API-11)

The worker collects the photos of address projects. Keep it running next to the server:

    uv run python -m app.worker

To see whether the live photo sources answer, and save what they send:

    uv run python scripts/check_photos.py --save photos/

## Picking the best photo (API-12)

The worker rates every photo on the roof itself and selects the best. The points and limits
in `app/rating.py` are starting values that nobody has tested on real roofs. To compare the
pick with your own eyes:

    uv run python scripts/rate_photos.py "200 E Main St, Lexington, KY" --save photos/

In the saved pictures yellow is the map outline, and red the outline lined up with the photo.

## Roof heights and pitch (API-13)

The worker reads free laser heights and suggests roof faces with their pitch. It is a
suggestion for a person to check. To see it for an address:

    uv run python scripts/check_heights.py "3308 Nantucket Dr, Lexington, KY" --save photos/

## The automatic drawing (API-14)

The worker draws the roof on the best photo. A person has to check it before it can be
confirmed. To see it for an address, without storing anything:

    uv run python scripts/draw_address.py "3308 Nantucket Dr, Lexington, KY" --save photos/
