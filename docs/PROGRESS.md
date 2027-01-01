# Progress

## Where things are

- Backend code: `roofmetry_API/` (the plan calls this `backend/`). Its `.env` holds `DATABASE_URL`; `.env.example` shows the shape without the password.
- Database: `roofmetry` (the plan says `roof`; `.env` points to `roofmetry`). User `roof`. PostgreSQL 18.6 on this computer.
- Schema: all tables, the trigger function and Alembic's `alembic_version` live in the schema **`roof`** (setting `DB_SCHEMA`, default `roof`), not in `public`. Every connection sets `search_path` to it; `alembic upgrade` creates the schema if needed. `public` is empty.
- Table scripts (Alembic migrations): `roofmetry_db/migrations/`. `roofmetry_API/alembic.ini` points there, so `uv run alembic ...` is still run from `roofmetry_API/`. Models: `roofmetry_API/app/models.py`.
- UI code: `roofmetry_UI/` (the plan calls this `frontend/`). `npm run dev` opens it on http://localhost:5173 and passes `/api` on to the backend on port 8000 (or `API_URL`).
- If `uv` cannot download packages ("invalid peer certificate"), add `--system-certs`, e.g. `uv sync --system-certs`.

## Done

### DB-1: Database setup
- `uv` project with SQLAlchemy 2, Alembic, psycopg 3, pydantic-settings; settings (`PRODUCT_NAME`, `DATABASE_URL`), database session, Alembic.
- Migration `0001`: table `companies` with the default company `My company` (`00000000-0000-0000-0000-000000000001`).
- A password with special characters (such as `@`) in `DATABASE_URL` is escaped automatically.
- Clear messages when PostgreSQL is not running, the password is wrong, or the user or database is missing.
- Tests run on a separate database `roofmetry_test_<random>` that is removed afterwards; leftovers from stopped runs are removed at the next run.
- Done when: upgrade on empty `roofmetry` - yes; clear error messages - yes (tested); downgrade base + upgrade head - yes (tested); separate test database - yes (tested).

### DB-2: Projects and images
- Migration `0002`: tables `projects` (belongs to a company) and `images` (one per project), with every check from the plan and the index `projects_company (company_id, updated_at DESC)`. Models in `app/models.py`.
- Done when: deleting a project deletes its image - yes (tested); wrong `display_units`, `status` and `source_kind` are refused by the database - yes (tested).
- Also tested: defaults, name length, one image per project, unique `storage_key`, page and size checks, the index, deleting a company deletes its projects, and that the models match the migrations.
- Test cleanup now waits and tries again when a PostgreSQL background process is still connected to the test database (this caused one leftover test database during DB-1).
- 39 tests pass in all.

### DB-3: Outlines (what the person drew)
- Migration `0003`: table `outlines` (one per project, `revision`, `data`, `result`), model `Outline`. The migration gives every existing project an empty outline (`{}` / `{}`, revision 0).
- `app/projects.py`: `create_project` adds the project and its empty outline in the same transaction; `save_outline` saves in one `UPDATE ... WHERE project_id = :id AND revision = :revision` and returns the new revision, or `None` when the revision is old.
- Done when: two saves from the same revision, one succeeds and the other changes nothing - yes (tested one after the other, and with two connections at the same moment: the second waits, then changes nothing).
- Also tested: new project gets an empty outline, a rolled-back project leaves no outline, the migration fills in existing projects, revision cannot be negative, deleting a project deletes its outline.
- 50 tests pass in all.

### DB-4: Confirmed measurements (history)
- Migration `0004`: table `measurements` with every check from the plan, the function `measurements_are_final()` and the trigger `measurements_no_update` that refuses every `UPDATE`. Model `Measurement`. Downgrade removes trigger, function and table.
- Done when: an `UPDATE` on a confirmed row fails - yes (tested on every column, through plain SQL and through the model, and the row stays the same); deleting the project still removes its measurements - yes (tested).
- Also tested: one row per version, version 2 is added beside version 1, version >= 1, plan area > 0, estimated share from 0 to 1, area not below plan area (with the small rounding allowance), downgrade removes the function.
- Confirming itself (next version, same revision twice) comes in API-8.
- 72 tests pass in all.

### DB-6: Address, building and photos to choose from
- Migration `0005`: table `locations` (place, building as GeoJSON, heights, automatic drawing, preparation job) with index `locations_waiting`; `images` allows several photos per project with exactly one `selected` (`images_one_selected`), plus origin, pixel sizes, provider, credit line, dates and rating; `measurements.source`. Going down deletes the photos that are not selected first, then brings back the one-image rule.
- `app/preparation.py`: `claim_next_location` takes the oldest waiting project in one `UPDATE ... (SELECT ... FOR UPDATE SKIP LOCKED)`, sets it to `running` and counts the attempt. A row stuck in `running` for 10 minutes is taken again.
- Done when: two selected photos refused - yes (tested); address photo without its pixel size refused - yes (tested, also for the other required facts); projects made before the migration still open with their one image selected - yes (tested); two workers started together never prepare the same project - yes (tested step by step, and with two threads racing over 30 projects: each took 15, none shared).
- The DB-2 test "one image per project" now checks the DB-6 rule "one selected image per project".
- 98 tests pass in all.

### DB-5: Accounts
- Migration `0006`: tables `users` (unique `lower(email)`, role `owner`/`staff`) and `login_sessions` (only the token hash), and `measurements.confirmed_by` (`ON DELETE SET NULL`). The trigger `measurements_are_final()` now allows exactly one change: `confirmed_by` becoming null while every other column stays the same (whole rows are compared, so later columns are covered too). Going down brings back the strict trigger.
- `app/tokens.py`: `new_login_token()` gives the token for the browser and the hash to store.
- Done when: two users cannot share an email that differs only in capital letters - yes (tested, also across companies); deleting a user keeps their confirmed measurements - yes (tested: only `confirmed_by` becomes null, every other column unchanged).
- Also tested: the trigger still refuses every other change (null plus another column, another user, adding a user later), wrong role, login sessions end with their user, only the hash is stored, deleting a company, going down.
- Everything still belongs to the default company until API-9 uses these tables.
- 122 tests pass in all. Phase 1 (database) is complete.

### Schema `roof` (asked for after DB-5)
- Tables moved from `public` to the schema `roof`. The main database was empty apart from the default company, so its tables were removed from `public` and created again in `roof`.
- Tests prove every table and the trigger function are in `roof` and nothing is in `public`; a schema name that is not a plain name is refused. 132 tests pass in all.

### API-1: App skeleton
- FastAPI app in `app/main.py` (`create_app()`); start with `uv run uvicorn app.main:app --reload` in `roofmetry_API/`. The `/docs` title is `PRODUCT_NAME` + " API".
- One database session per request (`app/deps.py`, `get_db`), closed afterwards.
- Shared error shape `{"code", "message"}` for everything (`app/errors.py`): `invalid_request` (422), `not_found` (404), `method_not_allowed` (405), `database_down` (503), `internal_error` (500, no details shown). `ApiError(status, code, message)` for later modules.
- `GET /api/health`: `200 {"status": "ok", "database": "up"}`, or `503 database_down`.
- Done when: health 200 with the database up - yes; 503 with it down - yes; an invalid request returns `{code, message}` - yes (wrong type, missing field, broken JSON). All tested.
- Also tested: 404, 405, crash without details, docs title from the setting, one closed session per request. Tried by hand against `roofmetry` with the real server.
- 145 tests pass in all.

### API-2: Projects and upload
- `POST /api/projects` (multipart: `name`, `address`, `display_units`, `source_kind`, `page`, `file`), `GET /api/projects`, `GET /api/projects/{id}`, `DELETE /api/projects/{id}`, `PUT /api/projects/{id}/page`. Answers follow the shared contract.
- `app/uploads.py`: type from the file's first bytes (PDF, PNG, JPEG, WebP, TIFF); limits 40 MB, 100 megapixels, at least 400 px on the shorter side; working image is an RGB PNG, upright from EXIF, at most 6,000 px on the longer side; PDF pages at 200 dpi (pypdfium2, used by one thread at a time). Errors: `unsupported_file` (415), `file_too_large`/`too_many_pixels` (413), `damaged_file`, `locked_pdf`, `page_not_found`, `image_too_small`, `empty_file` (422).
- `app/storage.py`: `LocalStorage` with `put`, `get`, `delete` under `STORAGE_DIR` (default `data/` at the top of the repository, ignored by git). Per image: `<project_id>/<image_id>/original` (unchanged) and `working-<page>.png`.
- `get_project` in `app/projects.py` is the one lookup; it checks the company, and another company's project answers `404 project_not_found`. Until API-9 the company is always the default company.
- Page change refuses with `409 already_drawn` once the outline has a revision or any content, and with `409 not_a_pdf` for images.
- Done when: each file type, a sideways phone photo, a locked PDF, a damaged file, a renamed text file and a page that does not exist - all tested; a failed upload leaves no rows and no files - tested for refused files, a disk failure halfway and a database failure; deleting a project deletes its files - tested.
- Tried by hand with the real server: uploads, page change, refusal, list, delete. The test projects were deleted again.
- 193 tests pass in all.
- A multi-page TIFF is read as its first page only (the plan names pages only for PDFs).

### API-3: Serving, brightening and rating the image
- `GET /api/projects/{id}/image?version=original|brightened`. `original` is the working image. Caching: an `ETag` plus `Cache-Control: private, no-cache`, so the browser keeps its copy and gets `304` while nothing changed; a page change gives a new tag.
- `app/imaging.py`: `brighten` (LAB, gamma 0.6 on lightness, CLAHE clip 2.5 with 8 × 8 tiles; same width and height) and `rate_quality` (`blur` = scikit-image `blur_effect` on a copy at most 1,600 px, never enlarged; `dark_share` = share of pixels darker than 28; notes above 0.60 blur or 0.40 dark share). All limits are at the top of the file; they are starting values from the old app.
- The brightened copy is made on first request and stored as `brightened-<page>-v1.png` next to the working image; it is for looking at only. A page change removes it and rates the new page.
- `quality` is stored on upload. Notes advise and never refuse. Drawings get no shadow note.
- Done when: the brightened copy has exactly the same width and height - yes (tested, also odd sizes and a PDF); a picture with a dark half is visibly lighter there and its bright half is not washed out - yes (tested: dark half 22 -> 69, bright half 197 -> 190, contrast kept, no pixels turned white).
- The API-2 upload test now checks the filled `quality` instead of `{}`.
- Tried by hand with the real server; the test project was deleted again.
- 214 tests pass in all.

### API-4: Engine part 1, scale and areas
- `app/engine/` (plain functions, no database, web or files): `contract.py` holds the `Outline` and `Result` shapes; `measure.py` has `measure(outline, photo_scale=None) -> Result`. Engine version `0.4.0`.
- Scale by least squares over all references, each with its measured length and error. `photo_scale` (a `PhotoScale` with `m_per_px` and the original photo's `source_m_per_px`) gives `source: "map"`; references then only check.
- Plan area, roof area (× sqrt(1 + (pitch/12)²)), waste, totals by pitch. One section without pitch makes the total roof area `null`, never a partial sum.
- Issues: `no_scale`, `one_reference`, `references_same_direction`, `references_disagree` (warning > 1.5 %, blocker > 5 %), `coarse_image`, `no_sections`, `bad_shape`, `overlap` (warning > 0.2 %, blocker > 2 %), `no_pitch`, `steep_pitch`. All limits are at the top of `measure.py`. `shapely` is used for crossing and overlap checks.
- Not yet: `edges` is `[]`, `totals.lengths` is `{}` and `estimated_share` is `null` until API-5.
- Done when: the area rows of the API-5 table pass (gable 80 / 89.44, hip 96 / 107.33, gable with wing 112 / 125.22, within 0.1 %; also turned 17°, mirrored and in opposite corner order) - yes; one test for each issue code - yes (both levels where there are two).
- Test roofs are in `tests/roofs.py`, ready for API-5.
- 256 tests pass in all.

### API-5: Engine part 2, edges
- `app/engine/edges.py`: collects edges (sides split where another corner lies within 1.5 px; shared by two, outer by one, `crowded_edge` above two), the slope of each section from `low_edge` or `downhill_deg`, sloped lengths (shared edges averaged), outer types (`flat_edge`, `eave`, `high_edge`, `rake`) and shared types (`pitch_break`, `valley`, `ridge`, `hip`) by the rules and limits of API-5. A person's `type` in `edge_notes` wins; the rule's answer stays in `suggested_type`. Engine version `0.5.0`.
- New issues: `crowded_edge` and `no_low_edge` (blockers), `planes_disagree` (warning, skipped for wall and step flashing), `near_corners` (warning, under 4 px).
- Totals list every edge type with count, length and estimated length; `estimated_share` is the share of all edge length marked `estimated`.
- The Outline refuses a section with both `low_edge` and `downhill_deg` (from API-6 on this gives 422).
- Done when: the table passes (gable, hip and gable with wing: plan and roof area, ridge, hip, valley, eave, rake, within 0.1 %) - yes; also turned 17°, mirrored, in opposite corner order, and all three at once - yes.
- API-4 tests changed with the new rules: their sloped test sections now have a low edge, and the overlapping test squares no longer have corners 2 px apart (that is now `near_corners`).
- 294 tests pass in all.

### API-6: Saving the outline
- `PUT /api/projects/{id}/outline` with `{"revision", "outline"}` returns `{"revision", "result", "status"}`. The server measures and stores outline and result together; an old revision answers `409 revision_conflict` (one-statement check from DB-3).
- Saving a confirmed project sets it back to `draft`; its measurements stay. The project's `updated_at` moves.
- Refused with `422 invalid_outline` (`app/engine/validate.py`): unknown corner ids, repeated section ids, a `low_edge` that is not a side of its section, more than 300 sections (first 200) or 1,000 corners. Positions must be numbers: text, true/false, null, NaN and infinity answer `422 invalid_request`.
- Notes on edges that no longer exist are dropped (`edge_keys` in `edges.py`); notes of a section whose shape is being fixed are kept.
- Corners are stored exactly as sent: whole numbers stay whole, decimals keep every digit.
- Done when: the saved corners equal the sent corners - yes (tested with whole numbers and awkward decimals, value and type); saving a 50-section roof takes under 300 ms - yes (about 80 ms, slowest seen 212 ms, measured on the whole request).
- Address projects will pass the photo's scale to `measure` from API-12 on; until then saving always uses the known lengths.
- Tried by hand with the real server; the test project was deleted again.
- 330 tests pass in all.

### API-7: Shadow and hidden-edge check
- `app/engine/edge_check.py`: on photos, every edge longer than 8 px gets a strip of the grey working image read across it (7 px each side; in address projects at least 3 px of the original photo), skipping 8% at both ends, smoothed along the edge (9-pixel running mean).
- `shadow` when the strip's median is below 55; `no_clear_line` when less than 60% of the edge has a step of 14 or more. The step is read at one position and in one direction for the whole edge: a border is one continuous line, leaves change place and side. (The first version took the biggest step per row and read dense leaves as 95% clear; the made-up leaf test caught it.)
- Each unclear edge without a review is an `unclear_edge` blocker; `confirmed` or `estimated` clears it, and the edge still shows as unclear. Drawings are never checked. The check never moves a corner.
- `estimated_share` is now plan length of estimated edges over plan length of all edges, each edge once (API-5 used sloped lengths; that test was changed to the new rule).
- `result.roof_quality` (new field): blur and dark share on the roof only, when a scale and sections exist.
- The save endpoint reads the selected image; the last 8 grey images stay in memory.
- All limits together at the top of `edge_check.py`, marked as untested starting values. `scripts/edge_check.py <project id>` prints both measures for every edge, for tuning.
- `roofmetry_API/README.md` says what the check cannot do: a border placed on a shadow's edge by mistake is not flagged; a clear result is not proof.
- Speed: edges are found with numpy and all strips read in one pass. A 50-section save on a 6000 x 4000 photo takes about 150-170 ms (tested under 300 ms); without a photo about 30 ms for the engine.
- `scipy` is now a direct dependency (it was already installed through scikit-image).
- Done when: made-up pictures behave (clean border clear, black area `shadow`, leaf speckle `no_clear_line` on 5 different pictures, drawing never checked) - yes; no corner changes when the check runs - yes (input, model, picture and edge ends compared).
- Tried by hand with the real server and the script; the test project was deleted again.
- 357 tests pass in all.

### API-8: Confirming
- `POST /api/projects/{id}/confirm` with `{"revision"}` measures the saved outline again on the server (with the photo check) and stores a `measurements` row with the next version: full outline, result, areas, estimated share. The project becomes `confirmed`. Answers `201` for a new row.
- `409 not_ready` when any blocker is left: the message names them, and a `blockers` list (the issues) sits next to `code` and `message`. `409 revision_conflict` for an old or unknown revision. Nothing is stored in either case.
- Confirming the same revision twice answers `200` with the first row.
- New migration `0007`: `measurements.outline_revision` with a unique rule per project, so the database itself refuses a second row for one revision. Older rows keep it empty. Applied to the real database.
- Two confirms at the same moment: the project row is locked, the second waits and gets the first row. Should the database rule ever refuse a row, the request answers with the first row instead of failing.
- `GET /api/projects/{id}/measurements`: history newest first (version, revision, areas, estimated share, engine version, time).
- Done when: confirming with a blocker - yes (nothing stored, project stays draft); two confirms at the same moment - yes (the test holds the lock until both requests wait, then lets go; exactly one row; it fails when the lock is removed); editing afterwards leaves the first version unchanged - yes (every column compared before and after; version 2 is added).
- Tried by hand with the real server; the test project was deleted again.
- 375 tests pass in all.

### API-10: Address search and buildings
- Written fresh from the public documentation of the services; the old code is not used.
- `GET /api/address/search?q=`: the US Census service reads the typed text and gives a position along the street; Overture is then searched within 500 m for the same number and street. Found there: `exact`. Otherwise the Census position, `approximate`. Answer: `{"matches": [{label, match, lon, lat, attribution}], "note"}`. All matches are returned; with more than 5 none is looked up in Overture and `note` asks for the city or ZIP. **Different from the plan:** Census is asked first, because Overture's Kentucky addresses often have no ZIP or city. So only US addresses can be searched, and nothing can while Census is down.
- `GET /api/address/buildings`: Overture outlines within 60 m, nearest first, in pixels of a 1200 x 1200 photo of 160 x 160 m. `GET /api/address/photo` gives that photo. The quick photo is the newest one of the API-11 sources; elsewhere `photo` is `null`.
- `POST /api/projects/from-address` looks the building up again and stores project, empty outline and `locations` row; answers `202`. Without an outline, the clicked `x`, `y` becomes the place.
- Project answers now have `location` and `images` (shared contract).
- Errors: `no_house_number` (422), `address_not_found`, `no_photo_here`, `building_not_found` (404), `source_down` (503). When only Overture is down, a search still answers with approximate positions and says so in `note`.
- `python -m app.overture_index` builds the index of the newest Overture release (about 2 minutes) into `data/overture/index.npz`. **Run it monthly**; it is not scheduled. Without it, or when the release is removed, the answer is `source_down` and the log names the command.
- No address in the log: the web server's own request line is cut after `?` for `/api/address/`, database errors hide their values, and web errors drop the request.
- The antivirus on this computer (AVG) sets `SSLKEYLOGFILE`, which crashed Python ("no OPENSSL_Applink") on web requests. `app/sources/http.py` uses its own connection settings: certificates are checked, keys are not written.
- New library: `pyarrow` (Apache 2.0).
- Done when: saved answers cover exact, several, none, source down and no photo - yes; no automated test calls the internet (API-10 tests also block it) - yes; `scripts/check_sources.py` checks the live sources - yes; the address appears in no log line - yes (tested, and seen in the real server's log).
- Tried with the real server and one Lexington address: search, buildings, photo, create, delete. A search took 4 to 5 s, buildings and photo 3 to 11 s. The Trenton, New Jersey address was found, with its building and no photo.
- 450 tests pass in all. The API-7 speed test failed once while other tests ran at the same time (419 ms); alone it takes about 150 ms.

### API-11: Collecting the photos
- `python -m app.worker` (`--once` for one project) claims one waiting `locations` row at a time and goes through `photos`, `heights`, `drawing` (the last two do nothing until API-13 and API-14). A row left `running` for 10 minutes is claimed again.
- Stopping it at any moment is safe: a step's rows are stored in one transaction with the move to the next step; a cut-off step is done again and its half-written files are removed first. A worker whose project was taken over (it was too slow) stores nothing.
- `photos` step (`app/photos.py`): asks every source that covers the place for every year, keeps up to six, newest first (older ones are never downloaded). A source that is down is tried three times. One source down and another working: continues, and `prep_error` holds a note while the status is `ready`. No photo anywhere: `ready` with no image. Every source down: `failed` with "could not be reached, try again later", never "no photo here".
- Each photo is an `images` row (`origin = address`) with its dates, source, credit line, both pixel sizes and quality; the newest is selected until API-12 chooses.
- `app/grid.py`: one grid for every photo of a project. North up, centred on the building, 12 m past it on every side, 0.05 m per pixel or coarser to keep the longer side within 6,000 px. Measured in a transverse Mercator projection centred on the building (true metres, never Web Mercator). Photos in any projection are redrawn on it (pyproj and OpenCV); a 6000 x 6000 grid takes about 1 s. The grid is worked out again from the location's outline whenever it is needed.
- `app/sources/`: the photo source class (name, what it offers, area, pixel size, licence, credit line, `list_photos`, `fetch`) and the list `PHOTO_SOURCES`.
- New library: `pyproj`. Alembic no longer switches off the app's loggers when migrations run.
- Done when: a test building at known positions lands on the right pixels on two photos in different projections (UTM 7.6 cm and Web Mercator 15 cm, straight and turned) - yes, largest error 0.016 px (limit 0.5); stopping the worker in the middle and starting it again finishes once with no duplicate photos - yes (the real worker process is killed during a download, its whole process tree, then started again; each photo once, no leftover files, a third start changes nothing).
- Found while testing: on Windows the venv's python.exe is a launcher, so killing it left the real worker running. The test now kills the whole tree and checks the worker is gone.
- The address appears in no log line (tested).
- 400 tests pass in all.
- **The real photo sources (added later, written fresh from public documentation):** Kentucky 2024 and 2019 (the year differs by place), 2014, 2013, 2012; New Jersey 2025, 2020, 2015, 2012, 2007; Missouri 2023-2024; Vermont 2016 to 2024; Palm Beach County 2017 to 2026; Florida 2008 to 2020. List: `app/sources/states.py`.
- `app/sources/arcgis.py` reads every state that runs an ArcGIS ImageServer: a new state is one entry and one test. `app/sources/newjersey.py` reads parts of large tile files (`rasterio`) and joins tiles.
- Photos are asked for no finer than they were taken. Dates come from the service's catalogue or description where it has them, otherwise whole years. Missouri does not say whether a place was flown in 2023 or 2024, so both years are given.
- An empty (see-through or black) picture means no photo; an error means the source is down. After two failed photos the rest of that source is skipped.
- The quick photo of API-10 now uses the same list, so it works in every state above.
- `POST /api/projects/{id}/prepare` collects again after a failure or when no photo was found. Refused with `already_preparing`, `already_prepared` or `not_an_address_project` (409).
- `scripts/check_photos.py` asks the live sources. On 2026-12-29 all answered except **Florida, whose server was out of order (error 500)**: that source is written from its published description and has never been seen working.
- Every layer of every ImageServer state, and New Jersey across two tiles, puts a test building on the right pixels within 0.5 px (tested with made-up pictures in each state's projection).
- Tried with the real server and worker: a Lexington address gave 3 photos in 14 s, a Trenton address 5 photos in 68 s. The test projects were deleted again.
- 481 tests pass in all. Run in four groups at once, two `test_db1.py` tests failed because Windows could not start a helper program (0xC0000142); alone they pass.

### API-12: Picking the best photo
- `app/rating.py` holds all points and limits in one place. **They are starting values that nobody has tested on real roofs.**
- The map outline is lined up with each photo first (one shift, at most 3 m each way). Below a `match` of 1.3 no shift is used and the reason `not_aligned` is given.
- Borders visible: each whole side is read with the API-7 check, up to 0.15 m beside the outline, because map outlines are rough. A first version with 0.5 m let leaves pass as a perfect border on some made-up pictures; 30 leaf patterns are now tested.
- Blur is measured at the size of the original pixels, so an enlarged photo is not called blurred for that alone.
- `trees` comes from the infrared band: Kentucky, New Jersey, Missouri, Vermont and Palm Beach 2024 have one; elsewhere it is `null`. The limits were set on six real photos. Bare winter trees are mostly not counted.
- Reasons: `incomplete`, `borders_in_shadow`, `borders_hidden`, `trees_over_roof`, `coarse`, `blurred`, `old`, `no_outline`, `not_aligned`. The plan names five of them; `borders_hidden`, `blurred`, `no_outline` and `not_aligned` are added.
- Without a map outline, `border_visible` and `match` are `null`; light, detail and age then count for all 100 points, on a 12 x 12 m square around the place.
- The worker stores every rating and selects the pick. When no photo is usable, none is selected and `image` is `null`.
- Saving and confirming use the photo's own scale (`scale.source` is `"map"`). Known lengths only check it.
- `PUT /api/projects/{id}/image` switches the photo and measures again. Corners, sections and edge types stay; edge decisions are cleared; a confirmed project becomes a draft. With nothing drawn yet the revision stays 0. Drawing an untouched automatic drawing again comes with API-14, which makes that drawing.
- `GET /api/projects/{id}/image?image_id=` shows a photo without selecting it.
- `scripts/rate_photos.py` prints the ratings for a list of addresses and saves pictures with the outline (yellow: map, red: lined up).
- Done when: the clear photo is picked over a half-black and a speckled one, also when three years older - yes; switching moves no corner - yes; a 10 x 8 m roof measures 80 m2 without a known length - yes.
- One API-11 test now draws a roof in its made-up photo: an empty grey picture is no longer usable. Its checks are unchanged.
- Tried with the real server and worker on a Lexington address (25 s, 3 photos); the test project was deleted again. The script was tried on five real addresses.
- 526 tests pass in all (run in four groups at once, the two speed tests alone).

### API-13: Roof heights and pitch
- Written fresh: the old code is not on this computer. So "the ported tests pass" does not apply; `tests/test_api13.py` has 60 new tests instead. The pass rates of the old engine in the plan say nothing about this one.
- `app/sources/lidar.py`: Kentucky's own surveys (phase 3 and 2, found through the state's tile index) and USGS 3DEP (the public Entwine files). Only the blocks around the building are read, 5 to 15 s. The list of USGS areas (9 MB) is kept for 30 days in `data/usgs3dep/`. Kentucky's phase 1 (2010) is left out: too few points.
- `app/heights/`: plain functions. `planes.py` finds flat faces, `shapes.py` cuts the building outline where faces meet, `engine.py` has `roof_from_heights`. Each face has corners in metres on the project's grid, pitch, downhill direction (0 is north, 90 east, `null` when flat), its number of points, and its plane (API-14 needs that to see steps).
- Points can lie up to 2 m beside the map outline; they are moved onto it, so the photo's shift from API-12 fits the faces.
- Height units: a file that names its unit is believed (Kentucky phase 3). Otherwise the ground is compared with the official USGS elevation. **Kentucky's 2019 files are in feet and do not say so**; read as metres, a real 4/12 roof became 13/12. When the unit cannot be told, there are no faces.
- Flight dates come from the laser points' own clock. Files that only hold seconds of the week give the year of the index (Kentucky), or no date.
- Newest flight first, an older one only when the newer is too thin or shows no clear faces. When the newest shows no roof, no older one is used: the roof may be gone.
- No faces is a normal result: the project is `ready`, `heights` is `null`, and `prep.error` says why and asks for the pitch by hand. When a height source is down, the step is `failed`, the photos stay, and `POST .../prepare` tries only the heights again.
- `location.heights` answers `provider`, `captured`, `captured_from`, `captured_to`, `attribution`. `captured` is `null` when no single day is known. The faces stay in `locations.heights` for API-14.
- `scripts/check_heights.py` prints the faces for a list of addresses and draws them on the newest photo.
- New libraries: `laspy` (BSD) and `lazrs` (MIT).
- Done when: a made-up 6/12 gable gives two opposite faces of 6 within 0.1 - yes (also turned by 17, 45 and 90 degrees); no heights or too thin gives a reason and no pitch - yes; the ported tests - not possible, see above.
- Tried on real addresses. On a Lexington house the faces came out at about 4/12 in three surveys from different flights. Louisville and Springfield gave faces; Trenton was refused as too thin (about 2 points per square metre). With the real server and worker: ready in 35 s. The test project was deleted again.
- 586 tests pass in all (five groups at once, the two speed tests alone).

### API-14: The automatic drawing
- `app/drawing.py` (plain functions) turns the faces of API-13, or else the map outline, into an outline: corners closer than 0.3 m become one, a corner on another face's side is added to that face, faces narrower than 0.3 m go to their neighbour, nearly flat faces get pitch 0. Everything is moved by the photo's shift.
- Where two faces differ more than 0.3 m in height (more for steep faces) the edge becomes `wall_flashing` (along a level top) or `step_flashing` (along a slope).
- The worker stores it as revision 1 with `draft: "unchecked"` only while the outline is empty and at revision 0, under the project's lock. A copy is in `locations.draft`.
- When no photo is good enough, nothing is drawn until a person chooses a photo; then it is drawn on that one.
- `POST /api/projects/{id}/draft` puts the automatic drawing back on the selected photo; the waste percentage stays. Refused (409) with `revision_conflict`, `still_preparing`, `not_an_address_project`, `no_photo_selected` or `no_automatic_drawing`.
- `PUT /{id}/image` draws an untouched automatic drawing again for the new photo. Any change by a person (a corner, a decision, "checked") counts as touched; then no corner moves.
- New issues: `draft_unchecked` (blocks), `building_not_aligned`, `photo_newer_than_heights`, `heights_newer_than_photo`. The date warnings show only while a pitch still comes from the heights and the two date ranges do not overlap.
- Confirming fills `measurements.source` with photo and height facts (heights only when a pitch comes from them); a confirmed measurement shows it as `source`. Uploads keep `{}`.
- `app/measuring.py` holds the measuring that the endpoints and the worker share. Engine version is now 0.8.0.
- `scripts/draw_address.py` shows the drawing for an address on its best photo.
- Done when: the three API-5 roofs with corners up to 0.1 m off keep shared corners, edge types and areas within 2% - yes; an edit saved while the worker runs stays untouched - yes (also in the very moment of storing); an unchecked drawing cannot be confirmed - yes.
- API-12's tests now remove the automatic drawing first, because they test drawing by hand. The test for picking a photo with nothing drawn now uses a place without a map outline: with one, API-14 draws.
- Tried with the real server and three workers at once (about 45 s). A Lexington house looks right by eye. In Louisville and Burlington the drawing does not match the roof on the photo and needs redrawing by hand. The test projects were deleted again.
- 660 tests pass in all (six groups at once, the two speed tests alone).

### API-9: Accounts
- `POST /api/auth/signup` (`company_name`, `email`, `password`), `/login` (`email`, `password`), `/logout`, and `GET /api/auth/me`. The answer is `{"user": {id, email, role}, "company": {id, name}}`.
- The first sign-up takes over the default company and gives it its name, so older projects are kept. The company row is locked, so of several first sign-ups at once only one gets it.
- `app/accounts.py`: Argon2id hashes, 12 to 1024 characters. The cookie `session` lasts 30 days, is `HttpOnly` and `SameSite=Lax`, and holds a random token; the database holds only its hash. Signing out ends that browser only.
- New setting `ENVIRONMENT`: the cookie is `Secure` unless it says `development`. Without the setting the server is strict.
- A wrong email and a wrong password both answer `401 wrong_sign_in` after one password check of the same cost. Sign-up does say when an email is taken (`409 email_taken`).
- Limits (`429 too_many_attempts`, `retry_after_s`), per 15 minutes: 10 wrong tries for one account from one address, 50 from one address, 100 for one account. 10 sign-ups per hour from one address. They live in the server's memory: a restart forgets them, and several server processes would each count for themselves.
- `app/other_sites.py` refuses changing requests whose `Origin` is not the address the app was opened at (`403 other_site`).
- Every endpoint except health, sign-up and login answers `401 not_signed_in` without a sign-in. Confirming stores `confirmed_by`.
- Done when: signed in as company B, every project endpoint of company A answers 404, also the image in both versions - yes. That test and the 401 test read the list of endpoints from the app, so a new one cannot be forgotten.
- The older API tests now sign in first; their checks are unchanged.
- Tried with the real server on a temporary database, removed again: sign-up, me, another site, 10 wrong tries, sign-out. No email or password in the log.
- 711 tests pass in all (six groups at once, the two speed tests alone). Phase 2 is complete.

### UI-1: Skeleton
- React 19, strict TypeScript, Vite, React Router. The menu holds only Projects. Colours and spacing are CSS variables in `src/styles.css`.
- `src/api/client.ts` is the one API client: every failure becomes an `ApiError` with `code` and `message`. A 5xx without our error shape means the backend cannot be reached.
- `/status` says whether the server and its database can be reached, and looks again every 5 seconds.
- Browser tests (`npm run e2e`) use the installed Chrome and the real backend on a temporary database `<name>_e2e_<random>`, removed afterwards (`e2e/server.py`). They never touch the main database.
- Done when: stopping the backend shows a clear message instead of a blank page - yes, tested by really stopping a backend and starting it again. 4 unit and 2 browser tests pass.

### UI-9: Accounts
- Sign up, sign in, sign out. Someone who is not signed in goes to the sign-in page and afterwards back to the page they asked for. Inside the app the company's name is shown.
- When a session ends during work, a dialog asks to sign in again and the page behind stays. The refused request then waits and is sent anew (`withSession` in `src/api/client.ts`), so every later screen gets this without extra code. An account of another company is refused there, because the open work cannot be saved in it.
- `sh check.sh` runs the type check, unit tests and browser tests side by side.
- Done when: signing out in a second tab and signing back in - yes for loading a page. The part about an unsaved change is added with UI-5, as the plan says.

### UI-2: Project list and new project
- The list has name, address, status, roof area and last change, with search and a filter. The form uploads by choosing or dropping, with progress. A PDF with several pages goes to "Which page shows the roof?" first.
- `src/units.ts` is the only file that converts units; `src/dates.ts` writes the last change.
- Different from the pictures: the list shows a symbol instead of a small photo, and the PDF pages show only their number beside one large preview, because the backend has no small previews.
- Done when: a wrong file type shows the server's message and keeps what was already typed - yes. 9 unit and 8 browser tests pass in all.

### UI-3: Image viewer
- `src/viewer/view.ts` has the only two functions that convert positions, `toScreen` and `toImage`. Zoom from "fit to screen" to 16× with wheel, pinch, buttons or keys; pan by dragging, Space or the arrow keys. Lines and labels are drawn in screen pixels, so they keep their size.
- "Brighten shadows" lays the brightened copy over the image without moving the view. Notes from `image.quality` stand under "About this photo".
- In a project the menu folds to a narrow bar, as in the pictures. UI-13 adds folding by hand.
- Done when: converting there and back gives the same point at any zoom and pan - yes; a click on a known pixel gives that pixel at 1×, 4× and 16× - yes, the test finds the pixel in a real screenshot. 15 unit and 10 browser tests pass in all.

### UI-4: Known lengths
- Click both ends of a line and type its length: `40`, `40.5`, `40' 6"`, `40'6`, fractions of an inch, or metres. Ends can be dragged or moved with the arrow keys. Each length says what the drawing measures for it.
- With the keyboard: while a tool places points, the arrow keys move a cross over the image and Enter clicks there.
- `src/editor/store.ts` holds the drawing without React: undo and redo, and saving by itself 500 ms after the last change, one request at a time. A lost answer is not mistaken for a change in another tab. Changes that are not saved yet go on saving after the page is left (`openStores.ts`), closing the browser tab warns, and signing out saves first.
- The steps Scale and Draw stand on top; Undo, Redo and "Saved" too.
- Done when: the feet-and-inches reader has tests, including wrong input - yes (19 right, 18 wrong). 62 unit and 12 browser tests pass in all.

### UI-5: Drawing and correcting sections
- All drawing logic is in plain functions in `src/editor/outline.ts`: snapping, joining, splitting, moving, deleting. `DrawStep.tsx` only calls them.
- A click says before it happens what it joins ("Joins this corner", "Joins this side", "Closes the section"). Alt turns that off, Shift keeps 45° steps. The magnifier shows 4× (or twice the zoom, when that is more), also while placing known lengths.
- Two tools: "Draw a section" and "Select and correct". Corners can be dragged in both. Double-click on a side adds a corner in the second.
- With the keyboard: arrows move the cross, Enter places a corner, Enter again at the same place closes the section.
- A corner is not joined to another one of the same section if that would pinch the section into two.
- Moving a corner already clears the decision on its edges (asked for in UI-7).
- The missing part of UI-9 is done: signed out in a second tab, the change made in the first is saved after signing in again.
- Done when: tests cover joining two sections, adding a corner on a shared edge, moving a shared corner, and undoing each one - yes; a browser test draws a gable as two sections and finds one ridge - yes (the pitch is set over the API there, until UI-6). 76 unit and 18 browser tests pass in all.

### UI-6: Pitch and direction
- Pitch, water direction and edge types are plain functions in `src/editor/slopes.ts`. A pitch is typed (`6`, `6.5`, `6/12`) or picked from 0 to 12, with the degrees beside it. As soon as a section has a pitch and no direction, the app asks for the side; it is clicked on the image or chosen from a list. "None of them, turn the arrow" uses `downhill_deg`.
- "Use this pitch for all sections without one" is an offer; no pitch is ever filled in by itself.
- Every edge type has its own colour, line pattern and label. Clicking an edge changes its type or goes back to the suggested one.
- A project opens at the first step that is not done.
- Fixed on the way: a click on a drawn line took the keyboard away from the image.
- Done when: completing the gable roof shows 1 ridge, 2 eaves and 4 rakes with the right lengths - yes (10.00, 10.00 and 4.47 m). 82 unit and 20 browser tests pass in all.

### UI-7: Unclear and hidden edges
- The step "Check edges" lists the edges the server flagged, longest first, and zooms to each one. The two choices are "I can see it, the line is right" and "It is hidden, this is my best estimate". A decision can be taken back. Corners can be dragged there too.
- Any edge can be marked, also one the check did not list. For drawings (not photos) the panel says that lines are not checked.
- Hidden corner tool (`src/editor/hidden.ts`): two visible edges are extended until they meet. The two ends beside the hidden part become one corner there, or a corner that the person clicked moves there. All edges at that corner are marked as estimated. Lines under 10°, a crossing outside the image, and edges that meet already are explained and change nothing.
- Estimated edges are hollow lines with "est." on the label.
- Done when: a browser test uploads a photo with a blacked-out corner, sees the two edges flagged, resolves them and finds the estimated 10.00 m in the totals - yes. 86 unit and 22 browser tests pass in all.

### UI-8: Results and confirming
- The step "Results" shows roof area first, then flat area, squares, area with waste, lengths by type (with the estimated part beside each), and area by pitch. A missing number says "Not available yet" and why, never 0. While a change is being saved the old numbers are dimmed.
- "Left to do" and "Please check" list the server's items in plain words (`src/editor/issues.ts`), without ids of edges. An item zooms to its place, and "Go to ..." opens the step where it can be settled.
- Confirming saves first and confirms exactly the revision on the screen (`EditorStore.confirm`). Afterwards version and date are shown. Any change starts a new draft and says so.
- The print view (`/projects/:id/print`) has the diagram, the numbers, and a note about estimated edges. A project that is not confirmed prints as "Draft, not confirmed". Only the latest state can be printed; the API gives no full copy of older versions.
- Done when: one browser test runs upload, two known lengths, drawing a gable, pitches, resolving the edges and confirming, and the area is within 1% of the known 89.44 m² - yes. 94 unit and 25 browser tests pass in all.

### UI-10: Start from an address
- "New project" starts with "Find by address"; the form of UI-2 is the second choice. Name, address and units are kept when switching.
- The building at an exact address is preselected and must still be confirmed. A rough match preselects nothing. "My building has no outline" lets the person click its middle.
- While a project is prepared, its page asks the server every two seconds; the list says "Preparing" and looks again every five. After a failure: "Try again", and once photos are there "Go on and draw it yourself".
- "Open in Google Maps" is an ordinary link (`src/components/MapsLink.tsx`). A test checks that no page asks any address outside this computer.
- Three small additions to the API, with tests: `prep_status` in the project list, `distance_m` for each building, `lon` and `lat` in `location`.
- Browser tests use saved map answers (`e2e/saved_maps.py`) with the real preparation steps. Real addresses were not tried here.
- An address project needs the worker: `uv run python -m app.worker` in `roofmetry_API`.
- Done when: tests cover the normal way, a rough match, a place without photos and a source that is down; leaving and coming back shows the right state; the Google Maps link has latitude first - yes. 95 unit and 29 browser tests pass; one of them (the first of the run) only when repeated, because the computer was very busy.

### UI-11: Choosing the photo
- Address projects start with the step "Photo" instead of "Scale". All photos of a roof share one grid, so the view and the drawing stay in place when another is shown.
- Clicking a photo only looks at it. "Use this photo" changes it, and asks first when decisions about edges would be cleared. An automatic drawing that nobody touched is made again for the new photo by the server.
- If no photo is good enough, the reasons are listed for each, a person may still choose one, and the upload is offered. The other steps stay closed until a photo is chosen.
- "Check the scale with a length you know" opens the step of UI-4. The scale itself still comes from the map.
- Small addition to the API, with a test: `width_px` and `height_px` for each entry of `images`.
- API tests must run one at a time: each run first removes the test databases of other runs.
- Done when: a test looks at a second photo, goes back, then uses it, and every corner is at the same position - yes. 98 unit and 32 browser tests passed. The API tests for API-2 and API-9 to API-14 pass; one worker test ran out of its 60 seconds while the computer was busy and passed when repeated alone.

### UI-12: Checking the automatic drawing
- The Draw step opens with the automatic drawing, the area under "First estimate, not checked yet" and the button "The borders are right". Confirm stays closed until that is pressed; Results shows the same label.
- "Move the roof" (drag, arrow keys, Shift for 10 pixels) and "Split a section" (two places on its border) also work for uploads. Moving the roof clears decisions about edges, because they were made at the old place.
- "Go back to the automatic drawing" asks first. It cannot be undone; confirmed versions stay.
- The Pitch step shows "From roof heights, 2024" or "Entered by you". Date warnings are in plain words; when photo and heights are from the same year, it says which one is later.
- Done when: a test starts from an address, sees the first estimate, moves one corner, says the borders are right, decides the unclear edges and confirms; the corner is exactly where it was put - yes. 103 unit and 36 browser tests pass. In the last full run 35 of the 36 passed; the other one still expected the old heading of the Draw step, and passed after that was corrected.
- Not tried: real addresses with real photos and heights. All tests use saved, made-up answers.

### DB-8: Branding, reports, side photos and checked values
- Migration `0008`: company colour, contact line and logo; `projects.customer_name`; tables `reports`, `side_photos`, `checked_values`. From here on a migration holds exactly the SQL of the plan.
- `save_side_photo` in `app/side_photos.py` replaces the photo of a side and returns the key of the old file, so it can be deleted.
- New in `tests/test_schema.py`: the tables built from the models are compared with the migrated ones (every column, default, rule, index and sequence), and every step down must bring back exactly the tables from before.
- Done when: a second photo of the same side replaces the first - yes, also when several arrive at once; no report without a confirmed measurement - yes.
- The database does not check that a report's measurement belongs to the same project. API-18 has to.

### DB-9: Gutters, fascia, siding, commercial and several buildings
- Migration `0009`: tables `takeoffs` (one per product of a confirmed roof) and `building_groups`; a project can be one building of a group, with a label; a report belongs to one measurement or to one group, never both.
- Done when: two buildings with the same label in one group are refused - yes; deleting a group deletes its buildings - yes.
- Going down keeps the buildings as ordinary projects and deletes the reports of groups, because the older table cannot hold them.
- Deleting a group in the database leaves the files of its buildings on disk. API-23 has to delete those.

### DB-10: Customer requests, websites and prices
- Migration `0010`: tables `customer_prices`, `websites`, `requests` (model `CustomerRequest`); switches on the company; `projects.customer_user_id`; `measurements.automatic` for results no person confirmed.
- Done when: a domain can be verified by only one company at a time - yes, also when two try at the same moment; a request keeps its price after the price list changes - yes.
- A request stays when its project, website or customer account is deleted.

### DB-11: API keys, webhooks and usage
- Migration `0011`: tables `api_keys`, `api_usage`, `idempotency_keys`, `webhook_endpoints`, `webhook_deliveries`.
- `new_api_key` in `app/tokens.py` makes a key, its first 12 letters (to tell keys apart) and its hash. Only the last two are stored; 32 random characters stay unknown.
- Done when: the plain key appears nowhere in the database - yes, the test searches every row of every table; an unknown scope is refused - yes.

### DB-12: Credits, payments and partners
- Migration `0012`: tables `credit_prices`, `credit_packs`, `plans`, `credit_ledger` (model `CreditEntry`), `subscriptions`, `payments`, `payment_accounts`, `payment_events`, `commissions`; the counter `receipt_numbers`, from 1001; partner columns on the company.
- Nothing is for sale: there are no prices, packs or plans in the tables, and new ones start switched off.
- Done when: the same payment event stored twice is refused - yes; the same purchase cannot add credits twice - yes, also when it arrives four times at once.
- Closing a company keeps its payments and commissions. A partner that has commissions cannot be deleted; closing one has to be an own step (API-34, API-36).

### DB-13: Health checks, alerts and data keeping
- Migration `0013`: tables `schedules`, `check_runs`, `alerts`; on the company how long projects are kept and when it closes. Nothing is erased yet: API-36 does that.
- `raise_alert` in `app/alerts.py` opens an alert or updates the open one, in one statement.
- Done when: a second problem from the same source updates the open alert instead of opening another - yes, also when six workers see it at once. After closing, a new problem opens a new alert and the old one stays as it was.

### DB-7: People, roles, sign-in and email
- Built after DB-13, as the build order says. Migration `0014`: tables `memberships`, `invites`, `password_resets`, `emails`, `audit_log` (model `AuditEntry`); a person can belong to several companies; a login session belongs to one company. Everybody is signed out once.
- Different from the plan: sign-in keeps working. The sign-up, sign-in and session code of API-9 now uses the new tables. A person starts in the company they have belonged to longest. Switching, invites and the rules per role come with API-15.
- Only owner, manager and staff get in. Customers and partners have no rules of their own yet, so they are refused (`403 no_company`), like disabled accounts.
- The membership is checked with every request: somebody removed from a company is out at once.
- Done when: every user from before keeps company and role - yes, tested with real older tables; removing a person from one company keeps them in the other - yes.
- Going down is refused when a person belongs to several companies or to none, or has a newer role. Nothing is half done then.
- Deleting a company no longer deletes its people, only their membership. The DB-5 test about this was changed to the new rule.
- Left for API-16, where they are first used: encrypting `totp_secret` with a key from the settings, and clearing the `body` of a sent email.
- 841 backend tests pass in all. Phase 4 (database) is complete.

### After UI-12: when a photo server is down
- While the photo source of a place is down, the national USGS photo is shown for picking the building, marked as rough (`photo.rough` in `/api/address/buildings`). It is never used for measuring, so it is not in `PHOTO_SOURCES`. The area's own source is always asked first.
- When the rough photo cannot be had either, the message names the server that is down and the page offers the upload. The page of a failed preparation offers it too when there are no photos.
- Florida's server was still down on 2026-12-30, on all three of its published addresses. A real address in Gainesville now gets as far as picking the building; its photos for measuring still wait for that server.

### After UI-12: a rough national photo for an estimate
- When the photo sources of a place are down, the worker stores the USGS photo with the reason `rough` and without dates. It is never picked by itself. The Photo step warns that it is good for a rough estimate only; Results warns about its coarse pixels. This replaces the earlier rule that it is only used for picking the building.
- "Look for better photos again" (`POST /prepare`) replaces it, as long as nothing was drawn on it.
- Tried on a real address in Gainesville: photo in 22 s, roof heights (USGS 2019) in about 2 minutes. The automatic drawing came out badly: 32 jagged sections, because the roof has dormers and many small faces. It needs redrawing by hand.

### After UI-12: a cleaner automatic drawing
- `app/heights/simplify.py` runs between the faces from the heights and the drawing. Faces under 6 m2 (or 5% of a small roof) and strips under 1 m go to the neighbour they share most border with; borders bend only where they leave a straight line by more than 1.2 m; corners within 0.6 m of a corner of the building end in it. The stored faces are not changed, so "Go back to the automatic drawing" also gives older projects the cleaner drawing.
- Small dormers are no longer drawn. A person adds them where they matter.
- Compared on five real roofs. Gainesville: 32 sections and 372 edges became 20 and 68, without overlaps; still needs correcting. Farmington (Louisville): 11 faces became 8, clean, and now has a total area. The three Lexington roofs kept their sections. Total areas changed by at most 0.1%.
- A larger limit (12 m2) was tried and refused: it removed a real porch roof and a real hip.

### After UI-12: the rough photo is always the last choice
- Asked for by the owner. Good photos of the state and county sources come first. When none of them has a photo, or they do not answer, the rough USGS photo is offered (before: only when a server was down). It is still never picked by itself.
- `photo.rough_because` in `GET /api/address/buildings` says why: `server_down` or `no_better`. A project's photo carries `no_better_here` next to `rough`. The screens say which one it is, and offer "Look for better photos again" only where that can help.
- When the last choice does not answer either, the answer stays `source_down`, never "no photo".
- Two tests that stated the old rule were rewritten for the new one. API-10 and API-11 files: 109 pass. Browser tests UI-10 and UI-11: 11 pass.
- Known: the area of a source is a box, so a place just across a state border can be told that the neighbour's server is down.

### After UI-12: always a photo, and its quality told
- Asked for by the owner. Sorting and picking of good photos (`pick_best`) are unchanged. Only when it finds none, `pick_anyway` takes the best of the others (the whole roof visible first, then score, then newest), so the roof is always shown, drawn and measured. Before, a person had to choose first.
- `app/photo_quality.py`: every measurement judges the photo again along the borders drawn now (visible border, shadow, blur). `result.photo_quality` holds level (good, fair, poor), score, reasons, and whether it was checked on the map outline or the drawing. It never changes numbers, corners, the stored rating or the order of the photos.
- The Photo step always tells the quality; the other steps only when it is poor. Confirming still needs every check.
- "Look for better photos again" stays possible until a person changes the drawing (`location.can_look_again`). It then removes the untouched automatic drawing too.
- Tests of the old rule ("a person must choose") were rewritten for the new one. API: the full set gave 888 passed and 2 that listed the exact fields of the answers; after adding the new fields both files pass. Unit 103, browser UI-10 to UI-12 pass.
- Projects prepared earlier keep the old choice until "Use this photo" is clicked.

### After UI-12: the national photo in its full detail
- Found by the owner on 6731 NW 81 Blvd: the photo was blurrier than needed. The app asked the national service for 60 cm per pixel everywhere, but in Florida it has 30 cm.
- `find_detail` in `app/sources/arcgis.py`: ask for 30 cm as original pixels, count how often they repeat, and state the detail that is really there. Live on 2026-12-30: Gainesville 0.3 m, Denver 0.6 m.
- It is still marked as rough and still the last choice. Files test_api10 and test_api11_sources: 93 pass. The full set was not run again.
- Projects that already have the old photo keep it. A new project gets the sharper one.

### DB-14: Protection between companies
- Built earlier than the build order says, because it was asked for. Migration `0015`. PostgreSQL shows the login `roof_app` only rows of the company named in `app.company_id`; without a company, nothing. A signed-in customer (`app.customer_id`) sees only their own projects, requests and payments, and nothing else of the company except its name and prices.
- **The app does not use it yet.** It still signs in as the owner `roof`, which is not limited. API-38 switches it over; until then this protects nothing in daily use.
- The user `roof` may not create logins, so `roofmetry_db/app_login.sql` has to be run once by hand as `postgres`. Without it the migration stops with a clear message and changes nothing.
- `roof_app` can only add to `measurements`, `checked_values`, `credit_ledger` and `audit_log`. It cannot change a platform role or a partner's share.
- Ten functions answer the questions across companies: sign-in (4), sign-up, the worker's next job, website, request page and API key, and counts for the platform page. The old code was not available, so they are written fresh.
- `act_for` in `app/db.py` names the company for one transaction. It ends with every commit.
- Choices the plan leaves open: a commission is seen by the partner, not by the company it is about. `password_resets`, `emails`, `payment_events`, `schedules`, `check_runs` and `alerts` belong to no company and are closed to `roof_app`; API-15, API-16, API-30, API-32 and API-35 have to add functions for what they need.
- A report's measurement must belong to the same project. PostgreSQL now checks it for `roof_app`.
- Done when: no company sees nothing, and B never sees A, for every table - yes, 30 tables, for reading, adding, changing and deleting; a new table without a rule makes the test fail - yes; `roof_app` cannot change a confirmed measurement or a ledger row - yes.
- Tested on a temporary PostgreSQL 18. The two speed tests for saving (API-6 and API-7, under 300 ms) failed at times on the busy computer, the API-7 one also with the code from before DB-14.

### API-18 (first part): the roof report as a PDF
- Built early because a client asked for it, laid out like the owner's sample: cover, summary table, 3D diagram with waste chart, lengths, pitches, areas, side photos (when there are any), and how it was measured. `app/reports/roof.py`, `app/routes/reports.py`; in the UI "PDF report" under Results.
- Only from a roof that is confirmed as it is now. Each report is a new version; old files stay.
- Parapets, chimneys, skylights and solar panels are called "not measured", not 0 as in the sample. Pitches are rounded to whole numbers in the report; areas use the exact pitch.
- `reportlab` is new. `uv add` needed `--system-certs` on this computer.
- Tested: test_api18 13 pass; browser test `report.spec.ts` passes. In the full set 901 passed and 5 failed: one needed the new address in a list, three were read while DB-14 was being merged, one is the 300 ms speed test on a busy computer. Those files run again: 262 pass.
- Looked at page by page: the Gainesville roof only. A simple roof still has to be looked at by the owner.
- **Open in API-18:** materials page, older photo, 3D views from four sides, downloads as JSON, CSV, GeoJSON and DXF. Letters outside western European languages are written without accents or as "?".
- **Needed for the full sample:** uploading the logo, contact line and colour (API-17, UI-16) and the side photos (API-19, UI-17). The report shows them already once they are stored.
- **Found on the sample's own house, 6804 NW 81 Blvd:** the automatic drawing has sections that touch themselves and edges shared by three sections, so there is no total. The sample says 58.80 squares and 8:12; our heights give about 9:12.

### API-13 and API-14: a better automatic drawing when the map outline is wrong
- Checked on the house of the owner's sample report, 6804 NW 81 Blvd, Gainesville. Before: 24 sections, three of them broken, no total. Now: 14 valid sections, 5,457 sq ft, against about 4,990 on the map outline. The sample report says 5,880 sq ft; nobody has measured the roof itself, so neither is proven.
- The computer-drawn map outline there is wrong (fit 0.67). When the survey names building points and they fit the map outline by less than 0.80, the outline is traced from them (`_better_outline`). In every doubt the map stays: several parts, much larger or smaller, too few points, no building class.
- The photo is then matched again on ridges and hips too (`realign`). On the outer border alone it was about 3 m off.
- A dot-sized hole made the search run for ever, which ended as "no clear roof faces". Fixed. `simplify(mend=True)` repairs slivers, only when the drawing would be broken.
- `fill` was slow: 6731 NW 81 Blvd took 77 s, now 13 s with the same drawing (8,379 sq ft, 20 sections).
- Pitch at 6804: all large faces give 8.9 to 9.1 in 12. The sample says 8:12. Check it on site.
- Limits 0.80, 0.6 to 1.5 and 9 m were set on two houses only.
- Tests: all files run in two parts, 1,071 tests; all pass except the 300 ms speed test, which fails at times on this computer, also with the code from before.

### API-19 (first part): side photos, and a test logo
- Four side photos per project, under "PDF report" in Results. `app/routes/side_photos.py`, `src/editor/SidePhotos.tsx`. Each is saved anew as JPEG, upright and without hidden data such as the location; the day comes from the camera when it is known. Up to 25 MB.
- The logo is set with `scripts/set_logo.py` (`--test`, a file, or `--remove`) until UI-16 gives it a page. **The company "test house" now has the drawing that says TEST LOGO. Replace it before a report goes to a customer.**
- Done when: a photo with a location in it no longer has one after the upload - yes, tested.
- Tests: the seven backend files that use uploads, reports or accounts, 177 pass; unit 103 pass; browser `report.spec.ts` passes. The full set was not run again.
- **Open in API-19:** values checked on site, second height survey. **Open in API-17:** colour, contact line, logo page, virus scan, material settings.

### API-15: Team and roles
- `require(...)` in `app/deps.py` is the one rule about who may use a route; `Team`, `Manager` and `Owner` are its short forms. `RULES` in `tests/test_api15.py` is the table of the plan, route by route.
- Routes: `/api/team` (list, change a role, remove), `/api/team/invites` (invite, withdraw), `/api/invites/open` and `/api/invites/accept` (for the person with the link), `/api/companies`, `/api/session/company`, `/api/audit` (owner; filter by `action` and `actor`, older pages with `before`).
- Added to the plan: only an owner can make, change, remove or invite an owner; otherwise a manager could become one. A new invite to the same email replaces the old one. At most 100 open invites.
- Changed: customers and partners can sign in now, but get `403 not_allowed` everywhere except their own account and companies, until API-28 and API-34. The DB-7 test about this follows the new rule.
- **The invite is not emailed yet.** `POST /api/team/invites` answers with `token` once, for the link. API-16 sends it.
- The log keeps the email of the person and the name of the project. API-36 has to clear those when somebody or something is erased.
- Done when: every route with every role as in the table, and a new route without a rule fails - yes; the last owner cannot be removed or demoted - yes, also when two owners leave at the same moment, and an owner who is switched off does not count.

### API-16: Email, password reset and two-step sign-in
- `send_email` (`app/mail.py`) stores an email with the change it belongs to; the worker sends it in a thread of its own, so a link does not wait for a long roof. Six attempts, with pauses from 1 minute to 12 hours. A sent or failed email loses its body. The words are in `app/letters.py`.
- Without `SMTP_HOST`, emails become files in `data/mail` (development) or wait in the queue (production). **Not tried with a real mail service yet**: that needs the owner's SMTP settings, then `uv run python scripts/send_test_mail.py you@example.com`.
- Routes under `/api/auth`: `forgot`, `reset`, `password`, `logout-everywhere`, `account`, `two-step/start`, `two-step/on`, `two-step/off`, `two-step/recovery-codes`. Signing in answers `401 code_needed` when the account has a second step; the page then sends the same request again with `code`.
- Links in emails: `APP_URL/invite#<token>` and `APP_URL/new-password#<token>`. UI-15 has to build these two pages. Changed from API-15: the inviter no longer gets the token, so whoever joins has shown that the mailbox is theirs.
- `SECRET_KEY` in `.env` encrypts the secrets of the second step (`cryptography` is new). If it is lost, nobody with two-step sign-in gets in.
- Wrong codes: 10 per account in 15 minutes, apart from wrong passwords. The limits are still kept in the memory of one server process (API-9).
- The antivirus of this computer crashes Python's default encryption setup (`SSLKEYLOGFILE`), so SMTP uses `secure()` like the map services.
- Done when: the same code or recovery code twice is refused - yes, also at the same moment; a password reset does not switch the second step off - yes.

### API-17: Branding and safe uploads
- `GET` and `PUT /api/company` (name, colour, contact line, material settings), `GET`, `PUT` and `DELETE /api/company/logo`. Everybody of a company may read them, because its customers see its name and logo; owners and managers change them. Migration `0016` adds `companies.materials`, which holds only the values a company changed.
- The logo is decoded and saved again as PNG, so nothing else in the file survives. `scripts/set_logo.py` uses the same code.
- `read_upload` in `app/scanner.py` is the one way to read an uploaded file. A test compares the list of uploads with the routes of the app, so a new upload without the scanner fails.
- ClamAV is off until `CLAMAV_HOST` is set. When it is set and does not answer clearly, uploads are refused (`503 scanner_down`). clamd needs `StreamMaxLength 50M`, because drawings may have 40 MB.
- Done when: the EICAR test file is refused with a clear message - yes, at every upload, against a stand-in that speaks clamd's language. **Not tried with a real ClamAV**: it is not installed on this computer.

### API-18 (second part): materials, 3D views, older photo, files
- New pages in the PDF: 3D views from four sides, materials for every waste level, an older photo beside the one that was measured. The order is now: cover, summary, 3D diagram, lengths, pitches, areas, 3D views, side photos, materials, older photo, how measured. The layout of the owner's sample stays.
- `app/shape3d.py` works out how high each corner lies from borders and pitches. Without all pitches, or when the faces miss each other by more than 0.6 m, the views are left out. Walls are never drawn, because their height is not known.
- `app/materials.py`: the numbers follow the company's own settings (API-17). Starter and drip edge follow eaves and rakes, ice and water barrier eaves and valleys, cap ridges and hips.
- The older photo is the oldest one of the project that shows the whole roof and is at least a year older. Only projects from an address have one.
- `GET /api/projects/{id}/export/{json|csv|geojson|dxf}`, with `?version=` for an older one: only confirmed roofs. JSON and GeoJSON are in metres; CSV and DXF in the units of the project. GeoJSON needs a project from an address. `ezdxf` is new.
- Done when: the materials of the test roof (32, 2, 2, 2, 1, 13) - yes; an unconfirmed project cannot make a report - yes; **looking at the PDF of a simple and of a complicated roof page by page is for the owner**. The new pages were looked at here with two test roofs.

### API-19 (second part): values checked on site, second height survey
- `GET` and `POST /api/projects/{id}/checked-values` with `{key, value, unit, note}`. Keys: `edge:<edge key>`, `pitch:<section id>`, `area:<section id>`, `total_area`, `total:<edge type>`, `count:<word>`. Units: ft, m, sqft, squares, m2, pitch12, count; stored in metres. Only for a confirmed roof. The newest value for a key counts.
- A length more than 2% away from the drawing gives the warning `site_check_differs` with the border's key. The drawing, its revision and its state do not change. The answer also holds the new `result`.
- Reports made later have a page "Checked on site" with both numbers.
- Second survey: when another flight of another year covers the roof, every section is compared with it. More than 1/12 or 0.3 m apart gives `surveys_disagree`. It is one try without waiting, so the preparation takes one more download; when that fails nothing changes. Projects prepared before this have no second survey.
- Done when: a photo with a location in it no longer has one after the upload - yes (first part).
- Not tried with real surveys of one real house yet, only with made-up points.

### API-20: extra products, and gutters
- `app/takeoffs/`: one module per product, one result shape (`lines`, `drawing`, `issues`). Lines are in metres, square metres or pieces; the UI and the PDF turn them into the project's units. `PUT` and `GET /api/projects/{id}/takeoffs/{product}`. Confirming the roof again works every product out again with the same options; the old result stays with the old roof.
- Gutters: `ft_per_downspout` (10 to 80), `rainfall_in_per_hr`, `downspout` (`2x3` or `3x4`), and `downspouts`: `null` for the app's proposal, or a list of `{edge, t}` from a person. When a border is gone, its downspout is dropped with the warning `downspout_lost`.
- A section without an eave of its own gives its water to the section below. Eaves that meet on the photo but lie more than 0.3 m apart in height are two runs.
- Its own PDF: cover, drawing, quantities, how it was measured. `POST /reports` with `{"product": "gutter"}`.
- Done when: test roof two runs, 65.6 ft, 4 end caps, 2 downspouts, 4 at 20 in/hr - yes. L-shaped hip roof one closed run, 1 inside and 5 outside corners, no end caps - yes, also turned and mirrored.

### API-21: fascia, soffit and siding
- Fascia: `board_length_m`, `waste_pct`, `board_height_m`, `overhang_eave_m`, `overhang_rake_m`. Without a size the value is `unavailable` and says what to enter.
- Siding: `eave_height_m`, `north_deg` (uploads), `openings` with `side`, `width_m`, `height_m`, `count`. A wall stands under every outer border; between two roof levels too when the laser heights are known. Uploads without north have sides A (top), B, C, D, clockwise.
- The heights now also hold the ground's height and how much it falls. **Projects prepared before this need one typed eave height.**
- Done when: 124.3 ft of fascia and 9 boards - yes; 124 m² of wall with 60 below the eaves and 64 on the gable ends - yes.

### API-22: commercial roofs
- `parapets`, `objects`, `drains`, `level_heights`, `waste_pct`, `curb_height_m`. For parapets and objects `null` means the app's proposal; a list is what a person decided.
- `app/heights/above.py` reads walls and objects from the laser points during the preparation. The thresholds are those of the plan; how they are grouped is written new, because the old code is not here. **Tried only on made-up points, not on a real commercial roof.** A small flat face in the middle of the roof that lies higher than all round it counts as an object.
- Found on the way: the second survey (API-19) was not moved like the first when the map outline lies beside the house. Fixed, with a test.
- Done when: 1,000 m², 130 m² and 1,243 m² - yes. The engine with 300 sections and 40,000 m² - yes, tested. The drawing editor: see UI-18.

### API-23: several buildings in one job
- `POST /api/groups` with `name`, `address`, `customer`, `place` and 2 to 100 `buildings`. A building is picked on the photo (`building_id`, or `x` and `y`) or is a project made from an upload before (`project_id`). `GET /api/groups`, `GET` and `DELETE /api/groups/{id}`, `POST …/buildings`, `DELETE …/buildings/{project_id}` (the project stays), `POST …/reports`.
- States: `preparing`, `failed`, `open`, `changed` (after it was confirmed), `confirmed`. Only confirmed buildings count.
- The combined PDF: cover, a table of all buildings with totals and the missing ones with the reason, then one page per building. It is downloaded like every report. Only for the roof; the products beside it have a PDF per building.
- Deleting a job deletes its buildings, their files and its reports.
- `app/making_reports.py` now makes every report, so that background work can use it too.
- Done when: three buildings with one unconfirmed give a report with two and name the third - yes.

### API-24: reading drawings
- `GET /api/projects/{id}/proposals`: `corners`, `faces` (with `group`; 1 is the largest set of faces that touch, the others are often the title block), `pitch12` with `pitch_from` (`face` or `note`), `scale` with the words it came from and two ready `references` a person adds by confirming, `dimensions` found and agreeing, `warnings`. `status` is `nothing` for scans and photos, `failed` with a message for files that cannot be read. Nothing is drawn by itself.
- DXF files can be uploaded like drawings; their picture is drawn from their lines. DWG is refused with advice to save as DXF or PDF. **The file picker of the UI does not offer .dxf yet (UI-20).**
- `app/drawings/child.py` reads a file in its own process: 25 seconds, 700 MB, two at a time, no settings or keys of the server. The answer is kept beside the image. `pdfplumber` is new.
- Done when: a damaged or hostile file ends in a clear message - yes (a PDF that unpacks to very much, blocks in blocks, cut and broken files, a reader that hangs).
- **Open: "the same faces, scale and pitches as the old reader" cannot be checked, because the old code and its test drawings are not on this computer.** Instead 4 roofs were drawn as PDF and DXF with known right answers: turned, with gaps in the lines, turned pages, other units. Please try it with some real plans.

### API-25: customer requests
- For visitors: `POST /api/public/{public_key}/requests` (form field `data` with the answers as JSON, and an optional `file` up to 10 MB), `POST /api/public/follow`, `/follow/logo`, `/follow/report`. The private part of the link is sent in the body, so it stands in no log. For the team: `GET /api/requests?state=…` with counts, `GET /api/requests/{id}`, `/file`, `POST /start`, `DELETE`.
- States: `new`, `waiting_for_payment`, `in_work`, `done`. The one rule is `STATE` in `app/customer_requests.py`. Done means: the roof is confirmed as it is now, and every other product asked for is calculated without a blocker.
- The follow link is made from the id of the request and `SECRET_KEY`, so it is not stored and "Copy follow link" can show it again. **Another SECRET_KEY ends all follow links.** Without SECRET_KEY no request can be sent.
- A price is fixed when the request is sent. No price is shown when one of the products has none. A roof from the customer's own file has the price of `drawing`.
- Emails to customers carry the name of the company and answer to its `notify_email`. Nothing a visitor typed stands in them. The email "it is ready" goes out once.
- Limits: 10 requests an hour from one place, 200 to one company, and a hidden field `fax`.
- Erasing takes away the person's details, their file and the emails. The project stays with its address, without the customer's name.
- **Migration 0017** (`emails.from_name`, `emails.reply_to`, `requests.done_told_at`).
- **Changed from API-19:** the notes of checked values are no longer printed in the PDF, because customers get it. They stay in the app.
- Done when: the follow page never shows a draft, an internal note or a name of the team - tested at every state, also inside the PDF.

### API-26: request page and website form
- For managers: `GET /api/websites` (the request page and every website with its state, what is missing, the proof file and the script line), `PUT /api/websites/page`, `POST /api/websites`, `POST /api/websites/{id}/check`, `DELETE`, `GET /api/websites/{id}/plugin`, `GET` and `PUT /api/ordering` (products, prices, currency, pay first, downloads, email for new requests).
- For visitors: the page `/r/{slug}`, `/api/public/embed.js` for a website, and what the form asks for under `/api/public/{public_key}/…`. Limits: 60 address searches and 120 photos an hour from one place.
- The form is plain HTML, CSS and JavaScript in `app/form/`, served by the backend, because the rule about who may show it (`frame-ancestors`) has to come with the page. **UI-23 can use it as it is, or replace it.** `vite.config.ts` passes `/r/` on to the backend.
- The proof is `/.well-known/roof-verify.txt`. `app/outside.py` fetches it: only HTTPS, only public addresses, connected to exactly the address that was checked, every redirect checked again, 15 seconds, 64 KB. API-30 uses it too.
- The worker checks every proved website once a day. After 3 failed days the form is switched off and the company gets an email. A check by hand switches it on again.
- "Customers pay first" can only be switched on when an account for payments is connected (API-34).
- **Migration 0018** (`websites.problem`).
- Done when: works on a test page from another domain and is refused on one that is not registered - yes, in a real Chrome, also 320 px wide. A robot with 100 requests is slowed down after 10, a second visitor is not - yes.
- **Not tried: the WordPress plugin on a real WordPress** (`integrations/wordpress/`), because there is no PHP on this computer. And no real website with HTTPS was checked yet.

### API-27: automatic results
- `auto_prepare` (in `PUT /api/ordering`, for all websites of the company): a new request creates its project and drawing at once. A request that must be paid first is not prepared before.
- `auto_confirm` (also there) is **off, and cannot be switched on yet**: the server setting `AUTO_RESULTS_ALLOWED` stays false until the comparison with roofs measured by hand exists (API-39). Then `409 not_compared_yet` goes away.
- All limits stand in `app/automatic.py`. It confirms only when: roof heights and a usable photo exist, all pitches come from the heights, the drawing is the automatic one, no blocker and no other warning, no border is unclear (ridges too), the building is aligned, at most 5% trees, heights at most 6 years old, photo and heights at most 2 years apart. What is not known counts as not met: **a photo without an infrared band never passes, because its trees are not known.**
- The reasons are in `waits_for_a_person` of a project. Nothing is refused for good.
- Such a measurement has `automatic = true` and no `confirmed_by`. The first page of the report and the follow page say "Automatic. Not checked by a person." A person can check and confirm it afterwards.
- Only the roof is confirmed by itself. Gutters, fascia, siding and commercial roofs still wait for a person to choose their options.
- `app/confirming.py` is now the one place that stores a final measurement.
- The old checks (`gates.py`, `pipeline.py`) are not on this computer; the limits follow the list in the plan.
- Done when: each condition has a test that breaks only that one and finds the project waiting - yes.

### API-28: customer accounts and sharing
- `POST /api/public/follow/account` sends a link to open an account, only to the address of the request. Opening it proves the address; then every request sent with it to this company belongs to the account. The link is an invite with the role `customer` and is used with the existing `/api/invites/accept`.
- For a customer: `GET` and `POST /api/my/requests`, `GET /api/my/requests/{id}`, `…/report/{product}`, `GET /api/my/projects/{id}/report/{product}`, `GET /api/my/form`. A new request always has the address of the account.
- For the team: `GET` and `POST /api/customers`, `DELETE /api/customers/{id}`, and `PUT /api/projects/{id}/customer` with `{"customer_id": … or null}`.
- A shared project shows the reports the team made for the roof as it is confirmed now, never a draft. Reports of a customer's own request also need "customers may download reports".
- Somebody who works in the team stays in the team; their own requests are not linked.
- Done when: a customer who changes an id gets `404` for everything that is not theirs - tested with a customer of the same company, one of another company, and the same person signed in to another company.

### API-29: API for other software
- Owners make keys: `GET` and `POST /api/keys`, `DELETE /api/keys/{id}`, and `GET /api/usage?days=30` (calls by day). A key starts with `rk_`, is shown once, and only its hash is stored. It works only while the person who made it is in the team, with their role of today. Taking somebody out of the team stops their keys for good.
- `/api/v1` has 22 of the same routes as the UI (list in `app/routes/v1.py`): addresses, orders, uploads, state, result, geometry, reports, takeoffs, groups. A cookie opens nothing there, and a key opens nothing else. **Drawing and confirming are not there**, so an order waits for a person.
- `Idempotency-Key` for every POST and PUT (`app/only_once.py`): same content gives the first answer again, other content is `409`. After an error the key can be used again. Kept for 7 days.
- Limits: 120 calls a minute for each key, 30 of them for addresses; then `429` with `Retry-After`. All other "too many" answers of the app have this header now too.
- The page `/api/v1/docs`, with a guide and examples in curl, Python and JavaScript. The Python example is run in a test (its address search answers with a fixed place). The curl and JavaScript examples were not run.
- Two identical orders at the same moment create one project - tested with 2 and with 6 at once.
- `test_db11.py` expects 34 secret characters now (32 before), because the keys became longer.

### API-30: webhooks
- For owners: `GET` and `POST /api/webhooks`, `PUT` (off and on) and `DELETE /api/webhooks/{id}`, `GET …/deliveries`, `POST …/test`, `POST …/deliveries/{id}/again`. At most 10 addresses.
- Events: `project.needs_review`, `measurement.confirmed`, `project.failed`, `group.finished`, `request.created`. They hold ids, states and confirmed numbers, no names and no addresses. An event is stored together with what happened (`app/webhooks.py`).
- Signed in the header `Webhook-Signature: t=…,v1=…`. The secret is made from the id of the address and `SECRET_KEY`, is stored nowhere and shown once. **Another `SECRET_KEY` changes all secrets.**
- Six attempts: at once, then after 1 and 5 and 30 minutes, 2 and 12 hours. The worker sends them in a thread of its own, so a slow receiver does not hold up emails.
- Done when: `127.0.0.1`, private networks and metadata addresses are refused when added, and also at sending when the DNS changed since. Tested with 17 such addresses in IPv4 and IPv6. The connection goes to exactly the address that was checked, and redirects are not followed.
- Not tried with a real receiver on the internet.
- Old deliveries are not deleted yet; that comes with the cleaning jobs of API-36.

### API-31: credits and receipts
- `BILLING_ENABLED` is **off**: everything is free, `GET /api/billing` says `enabled: false`, and the other billing addresses answer `404`.
- When it is on: a roof is charged at its first confirmation (one from an uploaded file has the price of `drawing`, when there is one), another product at its first report. Correcting is free. Roofs that were confirmed while it was off stay free. Too few credits is `402`, no price is `409`, and then nothing is stored.
- A customer who downloads a report is never told about credits.
- For owners: `GET /api/billing`, `/entries`, `/receipts`, `/receipts/{id}` (PDF). The writer of the receipts is the setting `SELLER`.
- Operator command: `python -m app.operator --help` with `companies`, `grant`, `give-back`, `price`, `pack`, `plan`, `staff`, `partner`, `account`. Each change is in the activity log.
- Refunding money comes with API-32. A receipt number can be skipped when storing a payment fails; it is never used twice.
- Done when: 20 confirmations at once with 10 credits give exactly 10 charges - tested through the API.

### API-32: paying the platform with Stripe and Razorpay
- One interface (`app/payments/base.py`) with a Stripe and a Razorpay version. Both send the person to the provider's own page: Stripe Checkout, Razorpay Payment Links and Subscriptions. Written from their documentation as it stood on 2026-12-30. No new library.
- **Off** until `BILLING_ENABLED` and the keys are set (`.env.example` names them and the events to choose). A key without its webhook secret counts as not set up.
- For owners: `GET /api/billing/offers`, `POST /api/billing/buy` (a pack or a plan), `POST /api/billing/plan/end` (with the paid period; credits stay). Messages arrive at `POST /api/payments/{provider}/events`.
- Only a signed message adds credits. Each is stored once, without names, emails or cards, and each payment counts once as well. Another amount or currency, a payment made twice, two plans at once: nothing is added wrongly, and an alert opens.
- Messages in the wrong order: the state of a plan is always asked again, and a refund that comes before its payment waits for it.
- A refund takes back the same share of the credits, rounded up; the balance can go below zero. The partner's share follows: smaller or reversed when it was still due, `owed_back` when it was settled.
- Operator: `python -m app.operator refund PAYMENT [--amount N] --reason "…"`. A plan that companies have keeps its price; make a new plan instead.
- Done when: the same event twice, wrong order, wrong signature, wrong amount - tested for both providers with stand-ins.
- **Open, second point of "Done when":** one payment, one renewal and one refund in the real test mode of each provider. This needs the owner's own Stripe and Razorpay accounts. Until then the module is not finished.
- Not sure: Stripe's page did not show its list of currencies without decimals, only ISK and UGX as special; the others follow ISO 4217. Check the first payment in such a currency.

### API-33: customers paying the company
- A company's own account: `GET /api/payment-accounts`, `POST /api/payment-accounts/stripe/start` and then `…/stripe` (the owner signs in at Stripe and comes back), `DELETE …/{provider}`. A Razorpay account is linked in the owner's Razorpay partner dashboard and then entered with `python -m app.operator account COMPANY razorpay acc_…`.
- The follow page says `can_pay`; `POST /api/public/follow/pay` leads to the payment page. The price is the one from when the request was sent. When it is paid, the request starts, and its project is prepared when the company chose that.
- A payment link for one project: `POST /api/projects/{id}/payment-link` (owner), sent by email or only shown. The customer opens `/pay#…`; `POST /api/public/pay/open` and `/api/public/pay`. `GET /api/customer-payments` lists all, `DELETE …/{id}` withdraws a link.
- Neither the name nor the address of the customer goes to the payment provider.
- Someone who pays twice: the company gets an email with the number of the second payment. The app never moves the company's money, so refunds are made in the company's own account; the app then shows `refunded`.
- When the access is taken back at Stripe, the account is removed, "customers pay first" is switched off, and the company is told.
- Done when: a payment for company A never marks a request of company B - tested with really signed messages from A's account, from ours and from an unknown one, for both providers.
- Stripe recommends another way (onboarding) for new platforms; OAuth is still the one it names for an account that exists already. Check in the Stripe settings that OAuth can be switched on.
- **Open:** not tried with real accounts. The pages `/pay` and `/settings/billing/connected` come with the UI.

### API-34: partners
- For somebody with the role partner: `GET /api/partner` (companies with the number of roofs measured, in all and in 30 days; commission by state and currency), `GET /api/partner/commissions`, `POST /api/partner/companies` (its owner gets an invite by email; 20 a day).
- The commission is written with each payment, with the share of that moment. A new share counts for new payments only.
- Operator: `partner COMPANY --share 12.5`, `partner COMPANY --of PARTNER`, `partner-user EMAIL COMPANY`, `commissions PARTNER`, `settle PARTNER USD AMOUNT --reason "…"`. The amount must be exactly the open one. What a partner owes back is subtracted.
- A partner sees no projects. So the owner of a company that has projects cannot become its partner person; use another account.
- Done when: a partner's answers contain no address, customer name or project id - tested on a company with projects, customers, reports and a payment.
- For API-38: counting measurements of other companies and inviting their owner needs functions in the database, because `roof_app` cannot see other companies.

### API-35: platform page and health checks
- `app/health_checks.py`: checks on a timetable (`schedules`), run by the worker in its own thread. Each photo and height source, the two address services (every 6 hours), waiting projects, emails, webhooks (10 minutes), room for files and in the database, backups, payments against credits (every hour), websites, old data.
- A failed check opens one alert and the next failures only update it. It stays open until a person closes it with a note, also when it works again (`works_again`). After that the same problem is quiet for 7 days or until it had worked in between. Checks only report.
- `app/cleaning.py`: once a day old sign-ins, links, invites, sent emails, webhook messages, API answers and check results are removed. The check `old_data` sees when that does not happen.
- `GET /api/platform`, `/checks`, `/checks/{name}`, `POST /checks/{name}/run`, `/sources`, `/alerts`, `POST /alerts/{id}/close`. Only for `platform_role` (`python -m app.operator staff EMAIL admin`) in a browser that signed in with two steps. It opens no projects.
- Prometheus: `METRICS_ADDRESS=127.0.0.1:9100`, then `/metrics`. An address that the internet could reach is refused. With `ENVIRONMENT=production` the logs are JSON without emails, network addresses, questions in web addresses or the words of errors.
- Settings: `BACKUP_DIR`, `DATABASE_MAX_GB`, `METRICS_ADDRESS`.
- Tried with the real sources on 2026-12-30: all answer except Florida's server, which is still down.
- When the worker itself stands still, no check can say so: the platform page then shows `worker_running: false`. Backups themselves come with API-39.
- Done when: switching off one photo source opens one alert, and a second failure does not open another - tested.

### API-36: your data
- For owners. `GET /api/data`; `POST /api/data/exports` (the worker makes a ZIP with JSON and all files, 5 a day; the email leads to `/settings/data`, and the ZIP can be downloaded for 7 days by a signed-in owner only: `GET /api/data/exports/{id}/file`). Secrets are not in it.
- `POST /api/projects/{id}/erase` with the password: the project, its files and reports, the customer's request, their account when nothing else here is theirs, webhook messages, remembered API answers, sent emails, names in the log of actions, older ZIPs, and the reports of its group (make them again). The simple `DELETE` still exists; it keeps the name in the log.
- `PUT /api/data/keep` (30 to 3,650 days after the project was last used, or no limit), with `GET /api/data/keep?days=…` to see before what would go. `POST /api/data/close` and `/keep-company`: everything is erased after 30 days; the request pages close at once; a running plan has to be ended first.
- What stays for the books: payments, credits (with the project id they were charged for), commissions, and the name of a company that has paid orders.
- `app/erasing.py`, `app/exporting.py`, `app/keeping.py` (the worker). Files to delete are noted in `file_deletions` together with the erased rows, so none is forgotten. The health check `old_data` sees what should have gone.
- Migration 0019: `exports`, `file_deletions`, `emails.company_id`.
- Done when: after erasing, a search through all tables and all files for the project id and the customer's email finds only the entry in the credits - tested, also for a closed company.
- When photos were just being collected during the erasing, the folder is emptied a second time 15 minutes later. Until then its id stands in `file_deletions`.
- **Open:** backups made before still hold what was erased, until they are too old themselves (API-39: say how long they are kept). On a computer without a mail server the folder `data/mail` keeps the emails as files. For API-38: erasing changes the log of actions, which the login `roof_app` may not; it needs a function in the database.

### API-37: a second look by AI
- `GET` and `POST /api/projects/{id}/second-looks` with `{revision}`: the roof on the photo and the borders go to Claude, OpenAI or Gemini; back come the doubtful borders with a reason and, if possible, a line `{a, b}` in pixels of the working image. `PUT …/{look_id}/decision` with `{edge_key, decision}` (`used` or `kept`) only notes what the person did. No route here writes to the drawing: "Use it" is a normal save by the UI.
- **Off** until `AI_SERVICE` (claude, openai, gemini) and `AI_API_KEY` stand in `.env`; `service: null` in the answer tells the UI to hide the button. `AI_MODEL` and `AI_PRICE` for another model than the usual one; `AI_LOOKS_PER_DAY` (20 for each company in 24 hours; failed and thrown away ones count, deleting a project gives none back).
- What is sent: only the cut-out roof as a new JPEG without facts about the photo, and numbered borders with kind and places. No name, address, label or id. Plans are refused (`not_a_photo`), because an address is often printed on them.
- The answer is checked strictly (`app/second_look/looking.py`). One thing wrong, and all of it is thrown away and stored as `thrown_away` without its words, but with its cost.
- Migration 0020: `ai_checks`, with tokens and the cost in millionths of a dollar (one look costs a few cents). New package: `anthropic`.
- OpenAI and Gemini are asked not to store anything (`store: false`). Claude Opus 5.6 needs an account that keeps data for 30 days. Google may use what is sent with a free key to improve its products: use a paid one.
- Done when: 20 kinds of wrong answers are thrown away, and the outline is the same before and after - tested with a stand-in.
- **Open:** never tried with a real key. The three services were only reached with a made-up key, which they refused. How good the advice is, is not known: try it on some roofs whose borders are known before switching it on for companies.

### UI-13: Left menu
- Groups and roles as in the plan, but only items whose page exists: Projects, Team, Your account. The table is `src/shell/menu.ts`; each later module adds its line there and in `e2e/ui13.spec.ts`. Customers and partners see only Your account until UI-24 and UI-27. Somebody who opens a page of another role lands on their own first page (`RolesOnly`).
- In the editor it starts as a narrow bar with tooltips. Folding is remembered in this browser, once for the editor and once for the other pages. On a phone it opens from a menu button.
- Somebody in several companies changes between them at the company's name. Open drawings are saved first, and other tabs follow. Signing in again after the session ended goes back to the company they were working in.
- **Open:** the number of new requests (UI-21), and the other items with their modules.
- Done when: each role sees the items of the table - yes, for the pages that exist; the whole menu works with the keyboard - yes.

### UI-14: Team
- Members with role and last sign-in, invites, roles, removing and leaving, each after a question. The activity log is for the owner, with a filter by kind and person.
- People are shown by their email: accounts have no name yet, although the pictures show one. That needs a column and API-16 fields.
- Done when: the last owner cannot be removed, and the page says why - yes, also when another tab still shows the button.

### UI-15: Your account
- Password, two-step sign-in with QR code (drawn in the browser with `uqr`, so the secret goes to no other service), recovery codes once with Copy and Print, sign out everywhere. Pages `/forgot-password`, `/new-password#...` and `/invite#...`.
- **Different from the picture:** no list of devices, because the server does not keep or list them (sign out everywhere works); no "Your name" when joining.
- Done when: browser tests for signing in with a code, with a recovery code and after a password reset - yes.

### UI-16: Branding and report
- **Branding** (`/branding`, owners and managers): name, contact line, logo, colour and material settings, with the cover of the next report beside them. It follows while typing. The preview copies the layout of `cover` in `app/reports/roof.py` with a made-up roof; change both together. The logo is saved at once, the rest with Save.
- A colour too light for white text gives a warning. The PDF already uses black letters on very light colours, and the page says so.
- **Report** is its own tab after Results: which products, the waste to highlight, who it is for, side photos, preview, all versions with date and reason, and CSV, JSON, GeoJSON (projects from an address) and DXF. Before the roof is confirmed it lists what is missing, with links.
- New in the backend: `waste_pct` in `POST .../reports` (only for that PDF; the measurement stays), and in the list `reason` for each version, `products` that can be printed now, and `new_site_values`.
- Each product is a PDF of its own. The checkboxes of the picture for single pages (3D views, materials, older photo) are not there: the PDF always has every page it has facts for. Products beside the roof appear once they are calculated (UI-18).
- **Open:** the list of materials beside the report as in the picture (it is in the PDF), "Share with customer" (UI-24), and the company's logo in the left menu.
- Done when: after a correction the tab says that the last report is out of date, and offers a new one - yes. It also does so after new values from the site.

### UI-17: Side photos and values checked on site
- Side photos are in the Report tab: drop, preview and the day it was taken.
- In Results, a confirmed roof has "Checked on site" at the area and at each kind of edge; single borders, pitches and sections are in the list of the form. Lengths in feet and inches or metres, areas in sq ft, squares or square metres. A note of at least 5 letters is needed, because the backend asks for it.
- Both numbers and their difference stand side by side. A border more than 2% away shows "Your site value is 1 ft 2 in longer. Correct this border?", with a button that zooms to it. The drawing is not changed.
- Done when: feet and inches such as 32' 6" can be entered, and a wrong entry explains the expected form - yes.

### UI-18: Gutters, fascia, siding and commercial
- Four tabs between Results and Report (`src/products/`): options on the left, drawing in the middle, numbers on the right. The first time a button works the product out; from then on it is in the list of the Report tab, and every change is saved and calculated by the server.
- Every number says Calculated, Proposed, Estimated or Not available, with the reason or what to enter.
- **Gutters:** runs, corners and downspouts on the picture. Downspouts are dragged along the eave, moved with the arrow keys, added, removed, or put back to the app's proposal.
- **Fascia:** level and rake lines. An empty size is "Not available", never zero.
- **Siding:** a drawing of each side in one scale, with typed openings. When north is told later, the openings stay on their walls. Where they stand on the wall is only an example.
- **Commercial:** levels in shades, arrows for the fall (yellow under 1/4 inch per foot), parapets, objects and drains to confirm, remove, draw or place. A typed height per level.
- While the roof is changed but not confirmed, the tabs show the old numbers and say so; the options are back after confirming. Undo is off in these tabs, because it would change the roof.
- Done when: changing the border and confirming updates every tab with the options kept - yes, tested in the browser for all four.
- Large roofs: a step of dragging a corner took 0.95 s with 200 sections; now about 0.12 s (`edgesOf` is worked out once per drawing).
- A drawing can now have 300 sections. The plan said 200 in API-6 and 300 in API-22; the owner chose 300 on 2026-12-31. A step of a drag then takes about 0.15 s.
- **Open:** the proposals for parapets and objects from real roof heights were not tried in the browser.

### The proxy of `npm run dev` and the browser tests
- On Node 24, Vite's proxy sometimes never ended an answer of about 64 KB or more, so a photo or PDF kept loading. `roofmetry_UI/proxy.ts` keeps the connections to the backend open, which ends this.

### UI-19: Several buildings
- New project has a third way, "Several buildings": click them on one photo in order and name them (also a building without an outline), or add a file for each. Code in `src/jobs/`, `PickBuildingsPage.tsx` and `JobPage.tsx`.
- With the keyboard: Space picks a building, its name can be typed at once, Enter goes to the next one, and after the last to the start button.
- The job page (`/projects/jobs/:id`) has a small drawing, state and area of each building, the totals, "Make combined report" with all earlier reports, "Add a building", taking one out (its project stays) and deleting the job. The jobs stand above the projects in the list.
- "Next building" is in the editor and on the pages for preparing. It saves first, passes over what is confirmed or still being prepared, and ends at the job page when nothing is left.
- Added to API-23 for this: `shape`, `left_to_do` and `draft_area_m2` of each building, `area_with_waste_m2`, `waste_pct` and `display_units` of the job, and `group` in the answer of a project.
- The state says "2 things to settle", not "1 edge to decide" as in the picture, because pitches and the scale count too.
- Done when: 20 buildings can be picked and named with the keyboard alone - yes, tested in the browser without a mouse.
- **Open:** one photo shows the buildings within 60 m of the address. A larger site needs "Add a building" with another address.

### UI-20: Reading a drawing
- After uploading a PDF with lines or a DXF, the Scale step begins with what was found: the scale with the words it came from, and the faces lightly on the drawing. A click, or a button for each face, adds it as a section with its written pitch; "Add all" is one step for undo. Code in `src/drawings/`.
- A scale that does not fit the written lengths shows the warning and recommends "No, set it myself". Shapes of the title block stay apart until asked for.
- The file pickers take `.dxf` now. A file that cannot be read says why, and can be tried again when the server was only busy.
- Done when: every proposal can be ignored and the roof drawn by hand - yes. A scan without lines goes straight to setting the scale - yes. Both tested in the browser.
- **Open:** tried with made-up drawings only, because no real plans are on this computer.

### UI-21: Requests
- `/requests` for the whole team, with filters and counts; `/requests/:id` (the link in the email) opens one beside the list. The menu shows how many are new. Code in `src/requests/`.
- A request shows contact, note, file, price, a small aerial photo with the building the customer chose, and the link to Google Maps. A picture can be started as a photo or a drawing; a PDF or DXF is always a drawing.
- When a colleague was faster, "Start measuring" opens their project. A request that waits for its payment can be started without it, and the page says so.
- Added to API-25: `outline` of a request, in pixels of the quick photo.
- `src/money.ts`, `src/components/Ask.tsx` and `CopyButton.tsx` are there for the next modules too.
- Done when: starting a request opens the editor with nothing to type again - yes, tested for an address, a drawing and a photo.

### UI-22: Request page, website and prices
- `/request-page`: the page of the company (copy, preview, change the address, close and open), the websites with their state, the steps to prove one, the line for a page and the WordPress plugin made for that website. `/prices`: products, prices, currency, how ordering works, and the email for new requests. Both for owners and managers.
- "Send results without a check" cannot be switched on yet and says why (API-27). "Customers pay first" is refused until an account for payments is connected; that comes with UI-26.
- The browser tests ask a stand-in for the website on this computer, never the internet.
- Done when: an unverified website says exactly which step is missing - yes: no file, a wrong line, no answer.
- **Open:** a real website with HTTPS, and the plugin on a real WordPress (as in API-26).

### UI-23: Pages for visitors
- The request form stays the plain page from the backend (`roofmetry_API/app/form/`), the same for the hosted page and websites. New in it: the focus stays where it was after a mistake, a screen reader hears what is going on, every place and building can be chosen without a mouse, and a place without an outline can be marked with the arrow keys.
- Mistake found and corrected: an address with two matches showed "[object HTMLButtonElement]" and nobody could go on.
- `/o/:token` is the follow page: steps, photo with the building, pay, download, and a link to open an account. `/pay#…` is the page of a payment link. Code in `src/visitors/`. After coming back from the payment page both wait for the confirmation (`usePaying.ts`); UI-26 uses the same.
- Added to API-25: `outline`, `photo` and the times of the steps in `/api/public/follow`, and `POST /api/public/follow/photo`.
- The browser tests have a stand-in for the payment provider. `@axe-core/playwright` checks names, roles and contrast.
- Done when: works at 320 px, with the keyboard, and with a screen reader - tested at 320 px with the keyboard only, and every step passes the automatic check for screen readers.
- **Open:** nobody has listened to it with a real screen reader yet.

### UI-24: Customer area
- `/my-requests`: requests with state, pay and download, and projects shared by the company. `/my-requests/new`: the same form as for visitors, inside the app (`GET /api/my/form/page`), without asking for the email again. Customers start here after signing in.
- "New request" is hidden while the company takes no requests.
- On the report step of a project the team shares it with a customer, invites one, or stops sharing (`src/projects/ShareWithCustomer.tsx`).
- Added to API-28: `GET /api/projects/{id}/customer` and `GET /api/my/form/page`.
- Done when: a customer never sees a menu item or button that answers "not allowed" - yes: a test opens every page a customer can reach, presses every button, and the server refuses nothing.
- **Open:** there is no page yet to close a customer's access (`DELETE /api/customers/{id}` is there).

### UI-25: API keys and webhooks
- `/software` ("API" in the menu, for owners): keys with rights and last use, webhooks with their last messages, "Send test" and "Send again", calls per day as a chart and a table, an example and the documentation. The address does not begin with `/api`, because that belongs to the backend.
- `src/components/ShownOnce.tsx` shows a secret once. The app now uses the data router of React Router (`main.tsx`), because only that one can hold back the back button.
- Done when: leaving the page after creating a key asks whether it was copied - yes: by the menu, the back button, "Done" and closing the tab.

### UI-26: Billing
- `/settings/billing` for owners. While billing is on: balance, what each product costs, packs, plans, "Cancel at the end of the period", movements with a link to the project, and receipts. Code in `src/billing/`.
- Below it the payments from customers: connect Stripe, payment links, withdraw, disconnect. This part also shows while billing is off, because "Customers pay first" needs a connected account. The menu then says "Payments", and no screen speaks of credits.
- Done when: after coming back from the payment page the screen waits for the confirmation, and does not claim success before it - yes: only a new purchase in the list of movements ends the waiting.
- **Open:** tried with a stand-in for Stripe only (as in API-32 and API-33). Nothing is shown for Razorpay accounts besides their name, because the operator connects them.

### UI-27: Partner page
- `/partner` is the first page of a partner: companies with their number of measurements (30 days and in all), "Add a company" with an invite for its owner, commission by state with a total per currency, and each commission. An ended partnership says so.
- Done when: nothing on the page names an address or a customer - yes: the test measures a house in the brought company and then searches the page and every answer of the server for its name, address, id and the owner's email.
- The mockup shows the share per company. The server gives it per payment, so the page lists each commission instead.

### UI-28: Platform page
- `/platform`, in the menu only for platform staff (`python -m app.operator staff <email> admin`). The server now says in `/api/auth/me` whether somebody is (`platform_staff`). Without two-step sign-in the page says what to do. The menu shows the product name there, and a way back to the company.
- Numbers, open alerts, closed alerts, sources, and checks with "Run now" and "Run all checks". After "Run now" the row says that it waits until a newer result is there. "Approve" and "Reject" are only for payments; they write down the decision and move no money, and the question says so.
- Done when: each alert says what happened, since when, and what to do - yes, checked for every open alert of the test.
- Found on the way: three server addresses of UI-23 and UI-24 had no line in the tables of access rules (`test_api9.py`, `test_api15.py`). Now they have.

### UI-29: Your data
- `/settings/data` for owners: export with progress, download and the link of the email; how long to keep projects; erase one project; close the company with the date, and "Keep the company" until then.
- "Erase one project" is not in the plan. The server could do it since API-36, but no page offered it. It removes more than "Delete": also emails, messages and older exports.
- Done when: each dangerous button names what will be lost before it does anything - yes, for all three (a keeping time, one project, the company). The tests also check that nothing is sent to the server before the password is given.
- **Differs from the mockup:** it promises an email 14 days before old projects are erased. The server sends no such email, so the page says that none comes. Tell me if you want it; that is a change in API-36.

### UI-30: Second look by AI
- A part of the step "Check edges", only when the server has an AI service (`AI_SERVICE` and `AI_API_KEY`) and the roof is on a photo, not on a plan. Code in `src/editor/SecondLook.tsx` and `suggestions.ts`.
- Before the first use it says that the photo goes to an outside service, and which one. Each person is asked once in each browser, and again when the service changes.
- Doubtful borders get a number on the photo and a card with the reason, "Show suggestion", "Use it" and "Keep mine". "Use it" is one step for undo; after undo the doubt is open again.
- Done when: no corner moves without a click on "Use it" - yes: after asking, showing, hiding, keeping and loading again, nothing was saved and all corners are where they were. "Use it" moves only the two corners of that border.
- **Open:** tried with a stand-in for the AI only. How good the suggestions of a real service are is not measured.

### API-13 and API-14: exact borders for houses built at right angles
- Asked for by the owner after comparing `docs/1.pdf` (a bought report) with our own for 6804 NW 81 Blvd, Gainesville. "Confirm" is not blocked by bad drawings: the owner decided so.
- The laser points there (15 per m2) show the gables and dormers. Our own cleaning step threw them away (faces under 6 m2 went to a neighbour, borders bent up to 1.2 m).
- New: `app/heights/regular.py`. It finds the direction of the house, lets faces look exactly four ways with shared pitches, drops blurred strips along hips, cuts the roof where faces really meet, and gives each piece to the face its points lie on, with as little border as they allow (minimum cuts). Low flat "faces" under 2.7 m beside a traced outline (hedges, fences) are left out; a flat roof that the map knows stays.
- Used only when 85% of the steep points follow the house and 90% of the points lie on the new faces. Any other roof, and any error, takes the way from before. Faces made this way carry `exact: true` in `locations.heights`; `app/drawing.py` then does not simplify them and sets edge types more precisely (dormer walls are step flashing; a cut through one face is `pitch_break`, no longer a valley).
- 6804 NW 81 Blvd, bought report / ours before / now: facets 35 / 14 / 23; ridges 117 / 63 / 112 ft; valleys 211 / 47 / 161; hips 286 / 103 / 185; eaves 401 / 180 / 218; rakes 119 / 115 / 127; wall flashing 60 / 55 / 35; step flashing 108 / 67 / 90; area 5,880 / 5,457 / 5,359 sq ft. Warnings that faces do not fit: 13, now 3. 6731 NW 81 Blvd: 20 faces became 34, such warnings 30 became 2.
- **Not the same as the bought report, and why:** it counts roof hidden under other roofs (eaves of dormers, seven pieces of 4 sq ft), which one drawing seen from above cannot hold. It has a hip at the south end of the garage where the laser points show a gable. It says 8:12; every large face measures 8.9 to 9.1 in 12. Nobody has measured the roof itself.
- Two Lexington houses the step was not tuned on (3308 and 3324 Nantucket Dr) match their photos by eye. The second showed a false strip along its ridge: fixed, with a test.
- Tests: 34 in `tests/test_regular.py`. The whole backend suite ran once before that last fix: all passed but `test_api26::test_huge_and_slow_answers` (a time limit under load; its file passes alone). After the fix all files that use heights or the drawing were run again and pass (`test_api27` alone: it does not bear other test files beside it).
- **Limits:** side walls shorter than about 1 m may be drawn as part of the valley. 201 N Mill St (2.6 points per m2) still takes the old way. The limits were set on two houses and made-up roofs.
- Projects made before keep their drawing: make the project again to get the new one.

### API-11: the 2020 photo of Alachua County, Florida (only for tests)

- New reader for photos that are offered as ready-made tiles (`app/sources/tiles.py`) and the source `alachua-county-ortho` (Alachua County Property Appraiser, 13 cm per pixel). It asks only for the tiles around one building. A missing tile (404) means "no photo here"; any other failure means "source down", so a photo never has a false hole.
- **Off** unless `ALACHUA_PHOTOS=true` stands in `.env`. It is on only on this computer.
- **Open: permission.** The county does not say whether its photo may be used in reports that are sold, and has switched off the download of whole areas. Ask the Property Appraiser before it is switched on for customers.
- The day of the photo is not published: it is stored as October 2019 to 12 August 2020.
- 6804 NW 81st Blvd, Gainesville: loads in 1 second, usable, but a poor photo of this roof: many borders lie in shadow or under trees. A tree and its shadow cover part of the front.
- Tests: `tests/test_alachua.py` (8). The whole backend suite passes (1,991). Google photos stay forbidden (Shared contract).

### API-12 and API-13: the drawing is moved on a photo only when the right place is clear

- Shadows and trees often offer several places where the roof fits almost equally well. Then the old code took one by chance, up to 3 m away. Now a place counts only when it fits at least 7% better than any place more than 0.8 m away (`CLEAR_FIT`, `RIVAL_M` in `app/rating.py`). Otherwise the drawing stays at its map position, with the warning that exists already (`building_not_aligned`).
- After the heights are read, every photo is lined up again with the roof faces, which have more lines than the outer border. Before, this happened only when the map outline had been replaced. Without a clear place there, the one found with a right map outline stays.
- Checked by eye on three real roofs, eight photos. 6804 and 6731 NW 81st Blvd, Gainesville: right on all four photos (before, 6731 was lined up only with the map outline, and was wrong on the national photo). 201 N Mill St, Lexington: near, but not exact, because the building is tall and leans in the photos; the national photo says "not clear".
- **Limits:** the 7% was set on these eight photos. A move of more than 3 m is never found. The score of a photo is still worked out at the first place, not the second.
- Tests: `tests/test_line_up.py`. Five of them fail without the new rule. Whole backend suite: 2,000 pass; `test_api26::test_huge_and_slow_answers` (a time limit) failed under load and passes when its file runs alone.

### UI-7: all open edges as estimated at once

- On a dark photo nearly every edge needs a decision: 82 of 92 on 6804 NW 81st Blvd, Gainesville. With two or more open edges, "Check edges" now has the button "Mark all ... open edges as estimated".
- It changes only edges without a decision. Those decided by hand stay, and one undo brings all back. The edges keep "est." in the results and the report, and the rule of the server is the same as before: every unclear edge needs a decision.
- Tests: one unit test, and one browser test that decides one edge, marks the rest, undoes, redoes and confirms. All 152 unit and 122 browser tests pass. On 6804 NW 81st Blvd with its real data, the server accepts the confirmation once the 82 edges are marked.

### UI-31: not started
- Their routes exist now (API-23 to API-37).

## Open

- Before the app goes on the internet: be the first to sign up there, because the first sign-up gets the default company. Behind a proxy, the server must be told to trust it (`uvicorn --forwarded-allow-ips`), or all visitors count as one address; the proxy must pass on the `Host`.

- The automatic drawing is only as good as the map outline and the faces. In Louisville the chosen building's outline did not match the roof on the photo; the Burlington row house came out untidy. Try more houses with `scripts/draw_address.py`.

- The height limits (`planes.py`, `shapes.py`, `engine.py`) are starting values, tried on seven addresses. Tall buildings, row houses and roofs under trees give untidy faces. Compare more houses with `scripts/check_heights.py`.

- **The photo pick and the line-up need a check by eye.** On five real addresses: Trenton and Springfield looked right. Lexington (a tall building that leans in the photo) picks 2019, although 2024 looks better. In Burlington the 2024 line-up is on the wrong lines, although its `match` is 1.81, so 1.3 may be too low. Run `scripts/rate_photos.py` on more ordinary houses before changing limits.

- Florida's photo source is not checked live yet. Run `uv run python scripts/check_photos.py --only florida` when the state's server works again. Until then a Florida address outside Palm Beach County answers `source_down`.
- The quick photo takes about 20 s in New Jersey (about 5 s in Kentucky): the 2025 files have no small versions for zooming out.
- Terms to check before selling reports: Palm Beach County and Florida state none. Missouri's CC BY 4.0 comes from the plan; the service itself shows no licence.
- The credit line and terms of KyFromAbove come from the plan; its own website showed no terms when checked. Overture's US addresses carry source-by-source terms (National Address Database). Check both before selling reports.
- Overture's index has to be built every month (see API-10).
- Next: follow the build order in `docs/prompts/`.
- The API-7 limits have only been tried on made-up pictures. Run `scripts/edge_check.py` on real photos and tune them.
- On GitHub both `main` and `develop` exist. Make `main` the default branch there, then delete `develop`.
- The plan file `docs/prompts/01-database.md` was changed (not committed) to describe separate projects `roofmetry-backend` and `roofmetry-frontend`, `docs/BUILD-ORDER.md` and `old-code`. None of these exist yet; the code is still in `roofmetry_API/`. Decide whether to move it.
