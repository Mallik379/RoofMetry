# Prompt 2 of 6: backend API

For Claude Code. Read this whole file, then build **only the module I name**, for example "Build API-4". Stop after each module, show me what you tested, and commit to git. The build order is at the top of `01-database.md`.

## Why the old app got borders wrong

I reviewed the code in `../roof-platform`. This is what the new app must not repeat.

| What the old code did | Where | What we do instead |
|---|---|---|
| Roof borders came only from laser points. The photo was used to show the roof and check quality, never to place a border | `backend/roofengine/imagery.py`, `pipeline.py` | The person places borders on the image itself |
| A border hidden by trees was left where the public map had it, and that map is often wrong | `outline.py`, `fit_outline` | Hidden edges are flagged one by one and marked as estimated |
| Hidden edges were counted as a share of the whole roof. Up to 25% could be hidden without stopping the report, and the edge itself was not marked | `pipeline.py`, `BLDG_EDGE_OBSCURED` | Every unclear edge needs a decision before confirming |
| An outline the person had corrected was fitted to the laser points again, so its edges could move. `boundary_confirmed` was recorded but did not prevent this | `pipeline.py`, `measure_roof` | **The server never moves a corner a person placed** |
| After measuring, a person could type a new number but not move a border. A roof on hold stayed on hold | `docs/QUALITY_CONTROL.md` | Borders stay editable, and results update at once |
| The photo came from the first source in a fixed list that covered the address. Only one source compared two years, and only for darkness. The photo was then checked, and a poor one put the job on hold | `providers/base.py` (`first`), `products.py` (`_image_gate`) | All free photos of the roof are collected and rated on how clearly the **borders** can be seen, and the best one is used |

**What the old address flow did, step by step:** it looked up the address, showed the map outlines of nearby buildings on an aerial photo, let the person pick one, and measured the roof from laser heights (LiDAR). So the photo was picked from the address, but the measurements were not calculated from it. The new app keeps the address flow and the laser heights, and adds the missing part: the borders are placed and checked on the photo.

Worth reusing as ideas, rewritten cleanly: the edge type rules in `edges.py`, the two-length scale check in `blueprint.py`, the image quality checks in `imagery.py`, and the safe upload reading in `blueprint.py`.

## Rules for every module

- Python 3.12+, FastAPI, Pydantic 2, SQLAlchemy 2, `uv`, `pytest`, `ruff`. Use free libraries whose licences allow commercial use. For PDFs use `pypdfium2`, not PyMuPDF, which is AGPL.
- The measurement engine lives in `backend/app/engine/`. It is plain functions with no database, web or file access, so the same input always gives the same output.
- Never guess silently. A value that cannot be worked out is `null` and comes with an issue explaining why. An automatic drawing is a suggestion until a person has checked it.
- Every project lookup goes through one function that also checks the company. A project of another company answers `404`.
- Every error has the same shape: `{"code": "revision_conflict", "message": "A sentence a person can act on."}`. This includes validation errors (`422`).
- Do not publish or display an accuracy percentage. It has not been measured against real roofs yet.
- **Do not take photos or heights from Google Maps, Google Earth or the Google Solar API.** Google's terms allow the Solar API only for planning and installing solar energy, and its policy page forbids tracing features from satellite imagery. Use only the free sources in API-10 and API-11, and show each source's credit line. A plain link that opens Google Maps in a new tab is fine (UI-10). The app never loads, stores or measures anything from Google.

---

## Shared contract

The backend and the React UI both use exactly these shapes. Lengths are metres, areas are square metres, pitch is rise per 12. Corner positions are **pixels of the working image**, with x to the right and y down.

### Outline (sent by the UI)

```json
{
  "references": [
    {"id": "r1", "a": {"x": 100, "y": 460}, "b": {"x": 300, "y": 460}, "length_m": 10.0}
  ],
  "corners": {
    "c1": {"x": 100, "y": 100}, "c2": {"x": 300, "y": 100}, "c3": {"x": 300, "y": 180},
    "c4": {"x": 100, "y": 180}, "c5": {"x": 300, "y": 260}, "c6": {"x": 100, "y": 260}
  },
  "sections": [
    {"id": "s1", "label": "A", "corners": ["c1", "c2", "c3", "c4"], "pitch12": 6, "low_edge": ["c1", "c2"], "downhill_deg": null},
    {"id": "s2", "label": "B", "corners": ["c4", "c3", "c5", "c6"], "pitch12": 6, "low_edge": ["c5", "c6"], "downhill_deg": null}
  ],
  "edge_notes": {
    "c1|c4": {"type": null, "review": "estimated"}
  },
  "waste_pct": 10,
  "draft": null
}
```

- `references` are level lines whose real length is known. In an address project they are optional, because the photo's scale is already known.
- `draft` is `null` when a person drew the roof, `"unchecked"` for an automatic drawing nobody has looked at, and `"checked"` once a person has said the borders are right. The UI sends it. Address projects use it from API-14 on.
- A section may also carry `"pitch_source"`: `"person"`, `"heights"` or `null`. Typing a pitch sets it to `"person"`. A missing `draft` or `pitch_source` means `null`.
- Two sections that touch use the **same corner ids**. That is what makes their shared edge a ridge, hip or valley.
- `low_edge` is the side water runs toward, at a right angle to it. A section with no such side uses `downhill_deg` instead: 0 is up on the image, 90 is right. Setting both is an error.
- An edge key is its two corner ids in alphabetical order, joined with `|`.
- `review` is `"confirmed"` (I can see this edge and it is right), `"estimated"` (it is hidden, this is my best judgement) or `null`.
- `type` is `null` unless the person overrides the suggested type.

### Result (sent by the server)

```json
{
  "engine_version": "1.0.0",
  "scale": {
    "source": "lengths", "m_per_px": 0.05,
    "references": [{"id": "r1", "given_m": 10.0, "measured_m": 10.0, "error_pct": 0.0}]
  },
  "sections": [
    {"id": "s1", "label": "A", "pitch12": 6, "plan_area_m2": 40.0, "area_m2": 44.72}
  ],
  "edges": [
    {
      "key": "c3|c4", "a": {"x": 300, "y": 180}, "b": {"x": 100, "y": 180},
      "sections": ["s1", "s2"], "type": "ridge", "suggested_type": "ridge",
      "plan_length_m": 10.0, "length_m": 10.0, "unclear": null, "review": null
    }
  ],
  "totals": {
    "plan_area_m2": 80.0, "area_m2": 89.44, "waste_pct": 10, "area_with_waste_m2": 98.39,
    "lengths": {"ridge": {"count": 1, "length_m": 10.0, "estimated_m": 0.0}},
    "by_pitch": [{"pitch12": 6, "area_m2": 89.44}],
    "estimated_share": 0.09
  },
  "issues": [
    {"level": "blocker", "code": "one_reference", "message": "Mark a second known length in another direction.", "section_id": null, "edge_key": null}
  ],
  "can_confirm": false
}
```

(The lists are shortened here. The real result holds every section, edge and edge type.)

- `scale.source` is `"lengths"` (known lengths) or `"map"` (the aerial photo's own scale).
- `unclear` is `null`, `"shadow"` or `"no_clear_line"`.
- `can_confirm` is true only when no issue has the level `blocker`.
- Edge types: `ridge`, `hip`, `valley`, `eave`, `rake`, `high_edge`, `flat_edge`, `pitch_break`, `wall_flashing`, `step_flashing`. The last two are set by a person, or by the automatic drawing when laser heights show a step. The rules in API-5 never suggest them, because a flat image does not show a height step.

### Endpoints

| Method | Path | Module | Purpose |
|---|---|---|---|
| GET | `/api/health` | API-1 | Is the app and its database up |
| GET, POST | `/api/projects` | API-2 | List, or create with a file |
| GET, DELETE | `/api/projects/{id}` | API-2 | One project with image, outline and result; or delete it |
| PUT | `/api/projects/{id}/page` | API-2 | Choose another page of a PDF |
| GET | `/api/projects/{id}/image?version=original\|brightened` | API-3 | The working image |
| PUT | `/api/projects/{id}/outline` | API-6 | Save the outline and get the new result |
| POST | `/api/projects/{id}/confirm` | API-8 | Store a final measurement |
| GET | `/api/projects/{id}/measurements` | API-8 | History, newest first |
| GET | `/api/address/search?q=` | API-10 | Places that match a typed address |
| GET | `/api/address/buildings?lon=&lat=` | API-10 | Building outlines near a place, with a photo to click on |
| GET | `/api/address/photo?lon=&lat=` | API-10 | That photo |
| POST | `/api/projects/from-address` | API-10 | Create a project from a clicked building |
| POST | `/api/projects/{id}/prepare` | API-11 | Collect the photos again after a failure |
| PUT | `/api/projects/{id}/image` | API-12 | Use another photo |
| POST | `/api/projects/{id}/draft` | API-14 | Go back to the automatic drawing |
| POST | `/api/auth/signup`, `/login`, `/logout` | API-9 | Accounts |
| GET | `/api/auth/me` | API-9 | Who is signed in |

`GET /api/projects/{id}` returns:

```json
{
  "id": "…", "name": "Lot 7", "address": "", "display_units": "ft", "status": "draft",
  "created_at": "…", "updated_at": "…",
  "image": {"source_kind": "photo", "file_name": "roof.jpg", "page": 1, "page_count": 1, "width_px": 4000, "height_px": 3000, "quality": {}},
  "revision": 0, "outline": {}, "result": {}
}
```

The list returns the same fields without `outline` and `result`, plus `area_m2` (or `null`). Until DB-3 is built, return revision `0` with empty `outline` and `result` objects, as shown.

**From API-10 on**, the same answer also has `location` and `images`. In an upload project `location` is `null` and `images` holds its one image.

```json
{
  "location": {
    "label": "12 Sample St, Lexington, KY 40507", "match": "exact",
    "prep": {"status": "ready", "step": "", "error": null},
    "heights": {"provider": "kyfromabove-lidar-p3", "captured": "2024-02-11"}
  },
  "images": [
    {
      "id": "…", "selected": true, "provider": "kyfromabove-ortho-p3",
      "captured_from": "2024-01-01", "captured_to": "2024-05-31",
      "m_per_px": 0.05, "source_m_per_px": 0.076,
      "attribution": "Commonwealth of Kentucky, KyFromAbove",
      "rating": {
        "score": 88, "usable": true, "border_visible": 0.94, "dark_share": 0.05,
        "trees": 0.02, "blur": 0.38, "shift_px": [6, -4], "match": 1.9, "reasons": []
      }
    }
  ]
}
```

- `image` stays the selected image. In an address project it is `null` until the photos are ready, and also when no photo was found.
- `prep.status` is `queued`, `running`, `ready` or `failed`. `prep.step` is `photos`, `heights` or `drawing`.

---

## API-1: App skeleton

**Build:** the FastAPI app, settings from environment variables, one database session per request, the shared error shape, and `/api/health`. The setting `PRODUCT_NAME` is `Roofmetry` by default, and the title on the `/docs` page is "Roofmetry API".

**Done when:** health answers `200` with the database up and `503` with it down, and an invalid request returns `{code, message}`.

---

## API-2: Projects and upload

**Build**
- `POST /api/projects` as a multipart form: `name`, `address`, `display_units`, `source_kind`, `page`, `file`.
- Accept PDF, PNG, JPEG, WebP and TIFF. Decide the type from the file's content, not its name.
- Limits: 40 MB, 100 megapixels, and at least 400 pixels on the shorter side.
- Keep the original file unchanged. Make a **working image** as PNG: turned upright from the photo's EXIF data, RGB, at most 6,000 pixels on the longer side. Render PDF pages at 200 dpi within the same limit.
- Put storage behind a small class with `put`, `get` and `delete`, on local disk for now.
- `PUT .../page` with `{"page": 2}` renders another PDF page. Refuse with `409` once anything is drawn, because positions would no longer match.

**Done when**
- Tests cover each file type, a sideways phone photo, a locked PDF, a damaged file, a renamed text file, and a page that does not exist.
- A failed upload leaves no database rows and no files. Deleting a project deletes its files.

---

## API-3: Serving, brightening and rating the image

**Build**
- Serve the working image with browser caching.
- `version=brightened` lifts shadows with OpenCV: convert to LAB, raise dark lightness values with a gamma curve of about 0.6, then apply CLAHE (clip limit about 2.5, 8 × 8 tiles). Make it on first request and store it.
- The brightened copy is **for looking at only**. All checks and measurements use the working image.
- On upload, store `quality` as `{"blur": 0-1, "dark_share": 0-1, "notes": []}`. `blur` is scikit-image `blur_effect` on a copy resized to 1,600 pixels. `dark_share` is the share of pixels darker than 28 of 255. The old app treated blur above 0.60 and a dark share above 0.40 as poor; use those as starting limits for a note such as "This photo is blurred. Borders will be harder to place."
- Notes advise. They never refuse an upload.

**Done when**
- The brightened copy has exactly the same width and height, so positions match.
- A test picture with a dark half is visibly lighter there, and its bright half is not washed out.

---

## API-4: Engine part 1, scale and areas

**Build:** `measure(outline) -> Result`, first with scale, section areas and totals.

- **Scale:** one factor for all references by least squares: `sum(pixels × length_m) / sum(pixels²)`. Report how far each reference is from it.
- **Plan area:** polygon area in pixels × `m_per_px²`.
- **Roof area:** plan area × `sqrt(1 + (pitch12 / 12)²)`.
- **Waste:** roof area × `(1 + waste_pct / 100)`.
- If any section has no pitch, the total roof area is `null`, not a partial sum.

| Issue code | Level | When |
|---|---|---|
| `no_scale` | blocker | No reference (uploads only) |
| `one_reference` | blocker | Only one reference (uploads only) |
| `references_same_direction` | blocker | No two references are at least 45° apart (uploads only) |
| `references_disagree` | warning above 1.5%, blocker above 5% | The largest reference error |
| `coarse_image` | warning | More than 0.10 m per pixel, or more than 0.20 m per pixel of the original photo in an address project |
| `no_sections` | blocker | Nothing drawn |
| `bad_shape` | blocker | A section crosses itself or has no area |
| `overlap` | warning above 0.2%, blocker above 2% | Sections overlap, as a share of total plan area |
| `no_pitch` | blocker | A section has no pitch |
| `steep_pitch` | warning | Pitch above 24 |

For uploads, one reference is enough to see live numbers. Two are needed to confirm, because one length cannot reveal a tilted photo or a stretched scan.

Write the function as `measure(outline, photo_scale=None)`. API-12 passes in the scale of an aerial photo. Until then it is always `None`.

**Done when:** the area rows of the test table under API-5 pass, plus one test for each issue code.

---

## API-5: Engine part 2, edges

**Build**

1. **Collect edges.** Take every side of every section. If another section's corner lies on a side (within 1.5 pixels), split the side there. An edge used by two sections is shared, and by one is an outer edge. More than two is a `crowded_edge` blocker.
2. **Slope of a section.** `d` is the unit vector pointing downhill. The uphill gradient is `g = -(pitch12 / 12) × d`. Without a pitch or direction, its edges have type and length `null`. A missing direction on a sloped section is a `no_low_edge` blocker.
3. **Length.** For an edge with unit direction `u`: `plan length × sqrt(1 + (g · u)²)`. For a shared edge, average both sections.
4. **Check that sections meet.** If `g · u` differs between two sections by more than 0.08, add a `planes_disagree` warning naming both. The pitch, low edge or corners are wrong. Skip this when the edge's type is `wall_flashing` or `step_flashing`, because the two sections are then at different heights.
5. **Type of an outer edge** (`n` points out of the section, `s` is its slope):
   - `s` below 1/12: `flat_edge`
   - `|g · u| / s` below 0.35, so the edge is about level: `eave` if water runs toward it (`d · n > 0`), otherwise `high_edge`
   - otherwise: `rake`
6. **Type of a shared edge.** `ra` is `ga · na`, where `na` points into section a. `rb` is `gb · nb`, where `nb` points into section b. `grade` is `|(ga + gb) · u| / 2`, and `steep` is the larger slope. Take the first match:
   - both slopes below 1/12: `pitch_break`
   - `ra` and `rb` have opposite signs and both are larger than 0.04 in size: `pitch_break`
   - the smaller size is at most 0.04, `steep` is at least 1/12 and `grade` is below 0.05: `pitch_break`
   - `ra + rb` is zero or more: `valley`
   - `grade` below `max(0.06, 0.25 × steep)`: `ridge`
   - otherwise: `hip`
7. Two separate corners closer than 4 pixels give a `near_corners` warning.
8. A person's `type` in `edge_notes` wins. The rule's answer stays in `suggested_type`.

**Tests with known answers.** Draw each roof at 0.05 m per pixel with all pitches 6/12. Results must match within 0.1%.

| Roof | Plan area | Roof area | Ridge | Hip | Valley | Eave | Rake |
|---|---|---|---|---|---|---|---|
| Gable, 10 × 8 m, ridge along the 10 m side | 80 | 89.44 | 10 | 0 | 0 | 20 | 17.89 |
| Hip, 12 × 8 m | 96 | 107.33 | 4 | 24 | 0 | 40 | 0 |
| Gable 12 × 8 m with a 4 m wide gable wing standing out 4 m from the middle of one 12 m eave | 112 | 125.22 | 18 | 0 | 6 | 28 | 22.36 |

In the third roof the wing's ridge runs 2 m into the main roof, so it is 6 m long, and each valley is 3 m.

**Done when:** the table passes, and also passes with each roof turned by 17°, mirrored, and with corners listed in the opposite order.

---

## API-6: Saving the outline

**Build**
- `PUT /api/projects/{id}/outline` with `{"revision": 4, "outline": {…}}` returns `{"revision": 5, "result": {…}, "status": "draft"}`.
- The server measures and stores outline and result together. The UI never calculates final numbers itself.
- An old revision answers `409` with the code `revision_conflict`.
- Saving a confirmed project sets it back to `draft`. Its confirmed history stays.
- Refuse unknown corner ids, repeated section ids, a `low_edge` that is not a side of its section, positions that are not numbers, and more than 200 sections or 1,000 corners. Ignore `edge_notes` for edges that no longer exist, and drop them.
- Store corners exactly as sent.

**Done when:** a test proves the saved corners equal the sent corners, and saving a 50-section roof takes under 300 ms.

---

## API-7: Shadow and hidden-edge check

This is the main fix for the old border problem. It runs on photos only. It **flags** edges and never moves them.

**Build**
- For each edge longer than 8 pixels, read a strip of the grey working image across the line: 7 pixels to each side (in an address project at least 3 pixels of the original photo, because the working image is enlarged), skipping 8% at both ends where other edges meet.
- Smooth **along** the edge before looking for a line. A roof border is continuous; leaves and grain are not.
- `unclear = "shadow"` when the strip is mostly very dark. Start with a median below 55 of 255.
- `unclear = "no_clear_line"` when less than 60% of the edge has a brightness step across it. Start with a step of 14.
- Every unclear edge without a `review` adds an `unclear_edge` blocker. Reviewing it as `confirmed` or `estimated` clears the blocker.
- `estimated_share` is the plan length of edges marked estimated divided by the plan length of all edges, counting each edge once.
- Keep the limits together in one place. **They are starting values that nobody has tested on real photos.** Add a small script that prints both measures for every edge of a project, so I can tune them.
- When a scale and sections exist, repeat the `quality` check on the roof area only.

**Be honest about its limits.** The edge of a shadow is also a clear line, so a border placed on a shadow by mistake will not be flagged. Say this in the README, and do not describe the check as proof.

**Done when**
- Made-up test pictures behave: a clean border is clear, a black area is `shadow`, random leaf-like speckle over the border is `no_clear_line`, and a drawing is never checked.
- A test proves that no corner changes when the check runs.

---

## API-8: Confirming

**Build**
- `POST /api/projects/{id}/confirm` with `{"revision": 5}` measures again, and stores a row in `measurements` with the next `version`.
- Answer `409` with code `not_ready` and the list of blockers if anything is unresolved, or `revision_conflict` if the revision is old.
- Set the project to `confirmed`. Confirming the same revision twice returns the first row instead of making a second.
- `GET .../measurements` lists the history.

**Done when:** tests cover confirming with a blocker, two confirms at the same moment, and editing afterwards, which must leave the first version unchanged.

---

## API-9: Accounts

Build this as the last module of phase 2.

**Build**
- Sign-up creates a company and its owner. If the default company has no users yet, the first sign-up takes it over, so existing projects are kept.
- Hash passwords with Argon2. Require at least 12 characters.
- Sign-in sets a random token in a cookie that is `HttpOnly`, `SameSite=Lax`, and `Secure` outside development. Store only its SHA-256 hash.
- A wrong email and a wrong password give the same answer and take the same time. Limit repeated attempts.
- Refuse changing requests whose `Origin` is another site.
- Every endpoint except health, sign-up and login now needs a signed-in user.

**Done when:** a test signs in as company B and gets `404` for every project endpoint of company A, including the image.

---

## API-10: Address search and buildings

API-10 to API-14 together are the address flow.

**Build**
- `backend/app/sources/` with one small class per free source and one list of them. Each says what it offers (addresses, buildings, photos or heights), the area it covers, its licence and its credit line. Port the ideas and readers from `../roof-platform/backend/providers/`: `base.py`, `geocoders.py` and `overture.py`. Copying these three is allowed. Tidy them and bring their tests from `tests/test_providers.py`.
- **Address search:** Overture addresses first, then the US Census geocoder. The Census position is worked out along the street, not at the house, so mark it `approximate`. Return every match and let the person choose. Never pick one silently.
- **Buildings:** Overture building outlines within 60 m, nearest first, with one quick photo of the same area. Answer in pixels of that photo, so the UI needs no map library:

```json
{
  "photo": {"url": "/api/address/photo?lon=-84.5&lat=38.05", "width_px": 1200, "height_px": 1200, "attribution": "…"},
  "buildings": [
    {"id": "b1", "corners": [{"x": 520, "y": 480}, {"x": 700, "y": 480}, {"x": 700, "y": 610}, {"x": 520, "y": 610}], "contains_point": true}
  ],
  "attribution": "© OpenStreetMap contributors, Overture Maps Foundation"
}
```

- `photo` is `null` when no free photo covers the place. Say so here, before a project is created.
- `POST /api/projects/from-address` takes `name`, `display_units`, `label`, `match`, `lon`, `lat`, and either `building_id` or `"building_id": null` with the clicked position as `x` and `y`. The server looks the building up again itself. It creates the project, its empty outline and its `locations` row, and answers `202`.
- Errors a person can act on: `address_not_found`, `no_house_number`, `no_photo_here`, and `source_down` (`503`, try again later). A source that is down must never be reported as "no data here".
- Overture publishes every month and keeps only the last two releases or so. The old app ships an index of one release, which will stop working when that release is removed. Add a command that builds the index for the newest release, and run it monthly.

**Done when**
- Tests with saved answers cover an exact match, several matches, no match, a source that is down, and a place without a photo. No automated test calls the internet. One separate script checks the live sources.
- The person's address appears in no log line.

---

## API-11: Collecting the photos

**Build**
- A worker, started with `python -m app.worker`, that claims one waiting `locations` row at a time and goes through the steps `photos`, `heights` and `drawing`. API-13 and API-14 add the last two. A step that fails because a source is down is tried three times. A project left `running` for 10 minutes is claimed again.
- **Ask every photo source that covers the place, and every year it has, not only the first.** Keep up to six photos per project, newest first when there are more.

| Source | Covers | Pixel | Terms |
|---|---|---|---|
| KyFromAbove | Kentucky | 7.6 cm | State open data |
| NJ Office of GIS 2025 | New Jersey | 15 cm | Free, also for paid products |
| Missouri 2023 and 2024 | Missouri | 15 cm | CC BY 4.0 |
| Vermont 2023 and 2024 | Vermont | 15 to 30 cm | Public domain, with credit |
| Palm Beach County 2025 and 2026 | That county | 15 cm | **Not stated.** Ask the county before selling reports |
| Florida state 2007 to 2021 | By county | 15 to 30 cm | **Not stated.** Ask the state before selling reports |

- Port `stateimagery.py`, `floridaimagery.py` and `kyfromabove.py` from the old `providers/` folder. Copying these is allowed. Change them so each can list all its photos of a place instead of returning the first good one.
- There is no free photo source at this detail for the whole country. Every other state or country needs its own small class. Keep that easy: one class, one entry in the list, one test.
- **Put every photo of a project on the same grid:** north up, centred on the building, reaching 12 m past it on every side, `m_per_px` of 0.05 or as much more as keeps the longer side within 6,000 pixels. The same pixel is then the same place on every photo, so switching photos never moves the drawing.
- The grid is measured in true metres around the building (a transverse Mercator projection centred there). Never measure in Web Mercator, which stretches lengths by about 27% at Kentucky's latitude.
- Store each photo as an `images` row with its dates, source, credit line and both pixel sizes.
- If one source fails and another works, continue and note it. If none has a photo, set `prep_status` to `ready` with no image. The UI then offers an upload.

**Done when**
- A test building with corners at known positions appears at the right pixels on two photos that use different map projections, within half a pixel.
- Stopping the worker in the middle and starting it again finishes the project once, with no duplicate photos.

---

## API-12: Picking the best photo

**Build**
- **Line the building up first.** Aerial photos are corrected at ground level, so a roof can appear up to a metre or two away from its map position. Find one shift for the whole outline that best fits the lines in the photo. The function `register` in the old `roofengine/imagery.py` does this. Below a `match` of 1.3 there is no clear fit, so use no shift.
- **Then rate each photo on this roof only,** not on the whole picture:

| Part | Points | How |
|---|---|---|
| Borders visible | 60 | Share of the building's border that the API-7 check finds clear |
| Not in shadow | 20 | Full marks with no dark pixels on the roof, none at a dark share of 0.40 |
| Detail | 10 | Full marks at 7.5 cm per original pixel, none at 35 cm |
| Age | 10 | Full marks when new, none at 8 years |

- `usable` is false when more than 1% of the roof is missing from the photo, the original pixel is larger than 35 cm, blur is above 0.75, or the photo is older than 8 years. An unusable photo is never picked automatically, but a person may still look at it or choose it.
- Pick the usable photo with the highest score. If two are within 3 points, take the newer one. If none is usable, select none and let the person decide.
- `trees` is the share of the roof covered by leaves, from the near-infrared band where the photo has one. It is shown as a reason. It is not scored, because leaves already make the borders less visible.
- `reasons` holds short codes such as `borders_in_shadow`, `trees_over_roof`, `coarse`, `old` and `incomplete`. The UI turns them into sentences.
- Keep all limits in one place. **The points and limits are starting values that nobody has tested on real roofs.** Add a script that prints the ratings of all photos for a list of addresses, so I can compare the pick with my own eyes.
- **Scale:** pass the photo's `m_per_px` to `measure`, and set `scale.source` to `"map"`. No known length is needed. If the person adds one anyway, use it only as a check: report `references_disagree`, and never change the map scale because of it.
- `PUT /api/projects/{id}/image` with `{"image_id": "…", "revision": 5}` selects another photo and measures again. Corners stay exactly where they are. An automatic drawing nobody has touched is drawn again with the new photo's shift. Every edge decision is cleared, because it was made on another photo.
- `GET /api/projects/{id}/image?image_id=…` shows a photo without selecting it.

**Done when**
- With made-up photos of the same roof, one half black, one under speckle and one clear, the clear one is picked, also when it is older by three years.
- A test proves that switching photos changes no corner a person placed.
- A 10 × 8 m roof on a map photo measures 80 m² without any known length.

---

## API-13: Roof heights and pitch

A photo from straight above does not show how steep a roof is. In an address project the pitch comes from laser heights (LiDAR), where they exist.

**Build**
- Port `usgs3dep.py`, `gps.py` and the height part of `kyfromabove.py` into `sources/`. USGS 3DEP covers most of the United States and is public domain.
- Port the height engine from the old `roofengine/` into `backend/app/heights/`: `elevation`, `planes`, `outline`, `arrangement`, `edges`, `solids`, `trace`, `surveys`, `measure`, `gates` and `units`, with their tests. Its core is `measure_roof` in `pipeline.py`. Copying is allowed here, because this is about 2,500 lines of worked-out geometry. Do not improve it while porting.
- One function, `roof_from_heights(building, point) -> faces | None`. Each face has a shape in metres, a pitch, a downhill direction and the number of laser points behind it. Without a `building`, start from the traced outline, as `suggest_outline` in the old `products.py` does.
- Keep the old check of height units. Heights in feet read as metres would make every pitch 3.28 times too steep.
- The old engine's pass, hold and fail decisions are **not** used to block anything. The person decides on the photo.

**Be honest about it.** On houses it had not seen before, the old engine passed its own checks on 187 of 240 roofs in Kentucky, 8 of 16 in Springfield (Missouri), 3 of 32 in New Jersey and 2 of 9 in Vermont. Expect to correct many automatic drawings, and more so outside Kentucky.

**Done when**
- The ported tests pass.
- A made-up set of points on a 6/12 gable gives two faces with a pitch of 6 within 0.1 and opposite directions.
- No heights, or heights too thin to use, gives `None` and a reason, never a made-up pitch.

---

## API-14: The automatic drawing

This turns an address into measurements without drawing by hand. It writes an ordinary outline, so everything after it works exactly as for an upload.

**Build**
- With faces from API-13: move them by the selected photo's shift, turn them into pixels, and join corners closer than 0.3 m into one shared corner. Each face becomes a section with `pitch12`, `downhill_deg` and `"pitch_source": "heights"`. Edges where the heights show a step get the type `wall_flashing` or `step_flashing`.
- Without heights but with a map outline: one section in the shape of the building, with no pitch. The person splits it and enters the pitch, and `no_pitch` blocks confirming until then.
- With neither: leave the outline empty. The person draws on the photo.
- Set `draft` to `"unchecked"`, measure, and store the result as revision 1 only if the outline is still empty and the project is still at revision 0. Keep a copy in `locations.draft`.
- **Once a person has saved anything, no background work may change the outline.** This is the rule the old app broke.
- New issues:

| Issue code | Level | When |
|---|---|---|
| `draft_unchecked` | blocker | `draft` is `"unchecked"` |
| `photo_newer_than_heights` | warning | The photo is newer than the heights, so the roof may have changed |
| `heights_newer_than_photo` | warning | The heights are newer than the photo |
| `building_not_aligned` | warning | No clear fit between the map outline and the photo |

- API-7 also runs on the automatic drawing, so its hidden borders are flagged one by one like any others.
- `POST /api/projects/{id}/draft` with `{"revision": 7}` puts the automatic drawing back, using the selected photo's shift.
- When confirming, copy the photo and height facts into `measurements.source`.

**Done when**
- The three test roofs of API-5, given as faces with corners up to 0.1 m off, become outlines with shared corners, the same edge types, and areas within 2%.
- A test saves an edit while the worker is still running, and finds the edit untouched afterwards.
- A project with an unchecked drawing cannot be confirmed.

---

## What comes next

Everything else the old app could do is in `05-backend-more.md`. Still not planned: borders found from the photo alone, photo sources for more states or countries, paid photo sources, and processing drone flights into one photo.

Have a patent lawyer look at the address flow before selling reports made with it, because competitors hold patents on measuring roofs from aerial photos.
