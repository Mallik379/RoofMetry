# Prompt 1 of 6: database tables

For Claude Code. Read this whole file, then build **only the module I name**, for example "Build DB-1". Stop after each module, show me what you tested, and commit to git.

## How to use the files

Put all the files in `roof-app/docs/prompts/`. Files 1 to 3 build the measuring app. Files 4 to 6 add the rest of the old platform afterwards: team, PDF reports, gutters, fascia, siding, commercial roofs, customer requests, API, billing and partners. `00-features.md` lists every old feature and where it went. The old code sits beside the project in `../roof-platform`. It is for reading only: do not change it, and do not copy whole files from it. The only exceptions are the readers for free data and the height engine, named in API-10, API-11 and API-13.

Build **all database modules first, then all backend modules, then all UI modules**, one at a time in this order:

| Order | Module | What it gives |
|---|---|---|
| **Phase 1: database** | | |
| 1 | DB-1 | Database connection and the first table |
| 2 | DB-2 | Projects and images |
| 3 | DB-3 | The drawn roof |
| 4 | DB-4 | Confirmed measurements that cannot be changed |
| 5 | DB-6 | Address and several photos |
| 6 | DB-5 | Accounts |
| **Phase 2: backend API** | | |
| 7 | API-1 | The backend starts and answers |
| 8 | API-2 | Projects and upload |
| 9 | API-3 | Showing and brightening the image |
| 10 | API-4 | Scale and areas |
| 11 | API-5 | Ridges, hips, valleys, eaves and rakes |
| 12 | API-6 | Saving the drawing |
| 13 | API-7 | Finding shadowed and hidden borders |
| 14 | API-8 | Confirming a measurement |
| 15 | API-10 | Address search and buildings |
| 16 | API-11 | Collecting the free photos |
| 17 | API-12 | Picking the clearest photo |
| 18 | API-13 | Roof heights and pitch |
| 19 | API-14 | The automatic drawing |
| 20 | API-9 | Accounts |
| **Phase 3: UI** | | |
| 21 | UI-1 | The first page in the browser |
| 22 | UI-9 | Sign up and sign in |
| 23 | UI-2 | Project list and upload |
| 24 | UI-3 | Zoom, move and brighten the photo |
| 25 | UI-4 | Set the scale |
| 26 | UI-5 | Draw and correct the roof |
| 27 | UI-6 | Pitch |
| 28 | UI-7 | Decide on hidden borders |
| 29 | UI-8 | Results and confirming |
| 30 | UI-10 | Find by address |
| 31 | UI-11 | Choose the photo |
| 32 | UI-12 | Check the automatic drawing |

Phases 4 to 7 are at the top of `04-database-more.md`. Module numbers show when a module was added to the plan, not the order. Follow the table.

- In phases 1 and 2 there is no screen yet. Each module is proven by its tests. From API-1 on, FastAPI also shows every endpoint on its own page, `http://localhost:8000/docs`, where I can try it.
- After UI-8, I compare the borders with real roofs before the next module.

## What we are building

**Roofmetry**, a roof measurement web app: React UI, Python FastAPI backend, PostgreSQL. It gives the roof area plus ridge, hip, valley, eave and rake lengths. A project starts in one of two ways:

- **Address.** The person types an address and clicks the building. The app collects free aerial photos, picks the clearest one, draws the roof and calculates the measurements. The person corrects the borders on the photo and confirms.
- **Upload.** The person uploads a drawing or a straight-down photo, sets the scale and draws the roof. This also covers places where no free photo exists.

Both use the same editor, the same measuring engine and the same results.

## Lessons from the old code

- It had 36 tables before its accuracy was proven. Start with four, and add the others only when their feature is built.
- Every value kept its history, and a correction never overwrote the original. Keep that idea (DB-4).
- It stored metres everywhere and converted to feet only on screen. Keep that.
- PostGIS was there for map addresses. **Do not install it.** One project has one place, so two numbers (longitude and latitude) and one building shape as GeoJSON are enough, and the geometry is worked out in Python. Add PostGIS only when you need to search many projects on a map.

## Rules for every module

- PostgreSQL 16 or newer (15 works, older does not), SQLAlchemy 2, Alembic, `psycopg` 3. Every change is a migration that can go up and down.
- Ids are `uuid`. Times are `timestamptz`. Lengths are metres and areas are square metres.
- Files live on disk or in cloud storage. The database keeps only their key.
- The SQL below is the target. Write it as an Alembic migration and matching SQLAlchemy models, with the same names and checks.
- Test against a real PostgreSQL database, never SQLite.

---

## DB-1: Database setup

**Build**
- PostgreSQL is already installed directly on my computer. Check its version first. 15 is the oldest that works, because DB-12 needs `NULLS NOT DISTINCT`. **Do not use Docker** before API-39. The connection is read from `DATABASE_URL` in `.env`, which I have filled in. Never show or commit its password. Add `.env.example` without the password, and keep `.env` out of git.
- `backend/` with `pyproject.toml` (managed by `uv`), a settings file, the database session, and Alembic.
- The first table, holding one default company. Every project belongs to a company from day one, so adding accounts later needs no data rebuild.

```sql
CREATE TABLE companies (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name       text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  created_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO companies (id, name)
VALUES ('00000000-0000-0000-0000-000000000001', 'My company');
```

**Done when**
- `alembic upgrade head` works on the empty database `roof`. When PostgreSQL is not running or the password is wrong, the message says so clearly.
- `alembic downgrade base` and then `upgrade head` also works.
- A test fixture creates a separate test database and removes it afterwards. The tests never touch the database `roof`.

---

## DB-2: Projects and images

One project is one roof. One project has one image that is measured. DB-6 later allows several photos to choose from.

```sql
CREATE TABLE projects (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id    uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  name          text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
  address       text NOT NULL DEFAULT '',
  display_units text NOT NULL DEFAULT 'ft' CHECK (display_units IN ('ft', 'm')),
  status        text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'confirmed')),
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX projects_company ON projects (company_id, updated_at DESC);

CREATE TABLE images (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id  uuid NOT NULL UNIQUE REFERENCES projects ON DELETE CASCADE,
  source_kind text NOT NULL CHECK (source_kind IN ('drawing', 'photo')),
  file_name   text NOT NULL,
  storage_key text NOT NULL UNIQUE,
  sha256      text NOT NULL,
  page        int  NOT NULL DEFAULT 1 CHECK (page >= 1),
  page_count  int  NOT NULL DEFAULT 1 CHECK (page_count >= page),
  width_px    int  NOT NULL CHECK (width_px > 0),
  height_px   int  NOT NULL CHECK (height_px > 0),
  quality     jsonb NOT NULL DEFAULT '{}',
  created_at  timestamptz NOT NULL DEFAULT now()
);
```

- `source_kind` matters: shadow and tree checks run on photos, not on drawings.
- `width_px` and `height_px` describe the **working image** the person draws on, not the original upload.
- `storage_key` is the folder for that image's files, such as `<project_id>/<image_id>`.

**Done when**
- Deleting a project deletes its image row.
- A wrong `display_units`, `status` or `source_kind` is refused by the database, proven by a test.

---

## DB-3: Outlines (what the person drew)

One working outline per project. It is saved as a whole, so a half-saved roof is impossible.

```sql
CREATE TABLE outlines (
  project_id uuid PRIMARY KEY REFERENCES projects ON DELETE CASCADE,
  revision   int   NOT NULL DEFAULT 0 CHECK (revision >= 0),
  data       jsonb NOT NULL,
  result     jsonb NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);
```

- `data` is the `Outline` and `result` is the `Result` from "Shared contract" in `02-backend-api.md`.
- JSON is used here on purpose. Corners, sections and edges are always read and written together, and separate tables would add joins with no benefit.
- `revision` goes up by one on each save. A save that names an old revision is refused, so two browser tabs cannot overwrite each other. Do this in one statement: `UPDATE ... WHERE project_id = :id AND revision = :revision`.
- Creating a project also creates its empty outline, in the same transaction.
- The migration gives every project that already exists an empty outline too.

**Done when**
- A test makes two saves from the same revision. One succeeds and the other changes nothing.

---

## DB-4: Confirmed measurements (history)

When a person confirms a roof, a full copy is stored. Rows are added, never changed.

```sql
CREATE TABLE measurements (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id       uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
  version          int  NOT NULL CHECK (version >= 1),
  engine_version   text NOT NULL,
  outline          jsonb NOT NULL,
  result           jsonb NOT NULL,
  plan_area_m2     double precision NOT NULL CHECK (plan_area_m2 > 0),
  area_m2          double precision NOT NULL,
  estimated_share  double precision NOT NULL CHECK (estimated_share BETWEEN 0 AND 1),
  created_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (project_id, version),
  CHECK (area_m2 >= plan_area_m2 - 0.000001)
);

CREATE FUNCTION measurements_are_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'confirmed measurements cannot be changed';
END $$;
CREATE TRIGGER measurements_no_update BEFORE UPDATE ON measurements
  FOR EACH ROW EXECUTE FUNCTION measurements_are_final();
```

- `estimated_share` is the part of all edge length that was marked as estimated, from 0 to 1.
- These rows are also the future training data for automatic borders, because each one is an outline a person checked.

**Done when**
- An `UPDATE` on a confirmed row fails, proven by a test.
- Deleting the project still removes its measurements.

---

## DB-5: Accounts

Build this after DB-6. Everything belongs to the default company until API-9 uses these tables.

```sql
CREATE TABLE users (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id    uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  email         text NOT NULL,
  password_hash text NOT NULL,
  role          text NOT NULL CHECK (role IN ('owner', 'staff')),
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX users_email ON users (lower(email));
CREATE INDEX users_company ON users (company_id);

CREATE TABLE login_sessions (
  token_hash bytea PRIMARY KEY,
  user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
  expires_at timestamptz NOT NULL
);
CREATE INDEX login_sessions_user ON login_sessions (user_id);

ALTER TABLE measurements ADD COLUMN confirmed_by uuid REFERENCES users ON DELETE SET NULL;
```

- `ON DELETE SET NULL` has to update a confirmed row. Change the trigger so it allows exactly one thing: `confirmed_by` becoming null while every other column stays the same.
- Store only a hash of the login token, never the token.

**Done when**
- Two users cannot share an email that differs only in capital letters.
- Deleting a user keeps their confirmed measurements.

---

## DB-6: Address, building and photos to choose from

Build this after DB-4 and before DB-5.

An address project has one place and several photos. One photo is selected, and that is the one the roof is drawn on.

```sql
CREATE TABLE locations (
  project_id      uuid PRIMARY KEY REFERENCES projects ON DELETE CASCADE,
  label           text NOT NULL,
  lon             double precision NOT NULL CHECK (lon BETWEEN -180 AND 180),
  lat             double precision NOT NULL CHECK (lat BETWEEN -85 AND 85),
  match           text NOT NULL CHECK (match IN ('exact', 'approximate')),
  geocoder        text NOT NULL,
  building_id     text,
  building        jsonb,
  building_source text NOT NULL DEFAULT '',
  heights         jsonb NOT NULL DEFAULT '{}',
  draft           jsonb,
  prep_status     text NOT NULL DEFAULT 'queued'
                  CHECK (prep_status IN ('queued', 'running', 'ready', 'failed')),
  prep_step       text NOT NULL DEFAULT '',
  prep_error      text,
  prep_attempts   int  NOT NULL DEFAULT 0,
  prep_changed_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX locations_waiting ON locations (prep_changed_at)
  WHERE prep_status IN ('queued', 'running');

ALTER TABLE images DROP CONSTRAINT images_project_id_key;
ALTER TABLE images
  ADD COLUMN origin          text NOT NULL DEFAULT 'upload' CHECK (origin IN ('upload', 'address')),
  ADD COLUMN selected        boolean NOT NULL DEFAULT true,
  ADD COLUMN m_per_px        double precision CHECK (m_per_px > 0),
  ADD COLUMN source_m_per_px double precision CHECK (source_m_per_px > 0),
  ADD COLUMN provider        text,
  ADD COLUMN attribution     text,
  ADD COLUMN captured_from   date,
  ADD COLUMN captured_to     date,
  ADD COLUMN rating          jsonb NOT NULL DEFAULT '{}',
  ADD CONSTRAINT images_dates CHECK (captured_to >= captured_from),
  ADD CONSTRAINT images_address_facts CHECK (
    origin = 'upload' OR (source_kind = 'photo' AND m_per_px IS NOT NULL
      AND source_m_per_px IS NOT NULL AND provider IS NOT NULL AND attribution IS NOT NULL));
CREATE UNIQUE INDEX images_one_selected ON images (project_id) WHERE selected;
CREATE INDEX images_project ON images (project_id);

ALTER TABLE measurements ADD COLUMN source jsonb NOT NULL DEFAULT '{}';
```

- `building` is the map outline the person clicked, as a GeoJSON polygon in longitude and latitude. It is null when the building is not on the map.
- `heights` says where the laser heights came from and when they were flown. It is `{}` when there are none.
- `draft` is the automatic drawing before anybody changed it. It is kept so a person can go back to it, and so drawings and corrections can be compared later.
- `m_per_px` is the size of one pixel of the working image. `source_m_per_px` is the size of one pixel of the original photo, which is what limits the detail.
- `measurements.source` records what a confirmed result was based on: photo provider, flight dates, pixel size, height survey and date.
- The preparation work is a row in `locations`, not a separate queue product. A worker claims it with `FOR UPDATE SKIP LOCKED`.
- Going down again must delete the photos that are not selected first, otherwise the old one-image rule cannot return.

**Done when**
- Two selected photos in one project are refused, and an address photo without its pixel size is refused. Both are proven by a test.
- Projects made before this migration still open, with their one image selected.
- Two workers started together never prepare the same project.

---

## What comes next

The other tables are in `04-database-more.md`. Do not add them before phase 4. PostGIS is not needed for any of them.
