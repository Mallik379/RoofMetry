# Prompt 3 of 6: React UI

For Claude Code. Read this whole file **and "Shared contract" in `02-backend-api.md`**, then build **only the module I name**, for example "Build UI-5". Stop after each module, show me a screenshot, and commit to git. The build order is at the top of `01-database.md`.

## What the old screens got wrong

I reviewed the code in `../roof-platform/frontend`. The new editor must fix these.

| Old behaviour | What we do instead |
|---|---|
| No zoom on the drawing or photo, so corners could not be placed precisely (`components/picker.tsx`, `app/app/blueprint/page.tsx`) | Zoom and pan, with a magnifier while placing or dragging a corner |
| A finished roof face could only be removed and drawn again | Any corner can be dragged at any time |
| Results appeared on another page after pressing a button | Results sit beside the image and update after every change |
| No way to brighten a dark photo | A "Brighten shadows" switch |
| The app showed one photo, chosen by the server from a fixed list, without saying why | The clearest photo is picked and the reason is shown. The others are one click away |
| Hidden edges looked the same as measured ones | Unclear edges are highlighted, and each needs a decision |
| Whole screens were packed into very long single lines of code | Small components, one job each |

## Rules for every module

- React 19, TypeScript in strict mode, Vite, React Router. Draw with plain SVG over the image. No canvas or map library is needed, also not for the address screens, because the server sends building outlines in pixels of a photo.
- The code lives in `frontend/`. In development, Vite forwards `/api` to the backend.
- The server does the measuring. The UI only draws, and converts units for display.
- Everything is stored in metres. Show feet, square feet and roofing squares (100 sq ft), or metres and square metres, following the project's `display_units`. Put conversion in one file with tests: 1 ft = 0.3048 m.
- Use plain words: "roof section" not "facet", "low edge" not "eave azimuth".
- Never rely on colour alone. Every edge type also has its own line pattern and a label.
- Everything works with the keyboard, and focus is always visible.
- Show the credit line of every aerial photo and map outline wherever it is visible, and on the print view.
- Tests: Vitest for logic, Playwright for the main flow.

| Edge type | Colour | Pattern |
|---|---|---|
| Ridge | red | solid |
| Hip | orange | long dash |
| Valley | blue | short dash |
| Eave | green | solid |
| Rake | purple | dash and dot |
| Other types | grey | dotted |
| Needs a decision | yellow outline around the line | as its type |

The editor has five steps along the top. A person can go back to any of them.

| Project | Step 1 | Step 2 | Step 3 | Step 4 | Step 5 |
|---|---|---|---|---|---|
| Upload | Scale (UI-4) | Draw (UI-5) | Pitch (UI-6) | Check edges (UI-7) | Results (UI-8) |
| Address | Photo (UI-11) | Draw (UI-5, UI-12) | Pitch (UI-6) | Check edges (UI-7) | Results (UI-8) |

---

## UI-1: Skeleton

**Build:** the app shell with a left menu that has only Projects in it for now (UI-13 adds the rest), routes, colours and spacing as CSS variables, one API client that turns `{code, message}` into an error the screens can show, and a page that reports whether the backend is reachable. The product name Roofmetry stands in `src/product.ts` only, and the browser tab shows it.

**Done when:** stopping the backend shows a clear message instead of a blank page.

---

## UI-2: Project list and new project

**Build**
- A list with name, address, status, roof area and last change. When it is empty, it explains the first step.
- A form for name, address, units (UI-10 later makes this the second of two ways to start), "Is this a drawing or a photo?", and the file by choosing or dropping. Show upload progress.
- For photos, this advice: "Use a photo taken from straight above. A bright, cloudy day gives the clearest borders."
- For a PDF with several pages, choose the page in the editor before anything is drawn.
- Deleting asks first, and names the project.

**Done when:** a wrong file type shows the server's message and keeps what was already typed.

---

## UI-3: Image viewer

The base for all drawing tools. Get this right first.

**Build**
- Zoom with the mouse wheel or pinch, centred on the pointer, from "fit to screen" to 16×. Pan by dragging the background or holding Space. Add buttons for zoom in, zoom out and fit.
- One function converts screen position to image pixels, and one converts back. Everything uses these two.
- Lines, handles and labels keep the same size on screen at every zoom.
- A **Brighten shadows** switch swaps to the brightened image without moving the view. Label it: "For viewing only".
- Show the notes from `image.quality`, if there are any.

**Done when:** tests prove that converting there and back returns the same point at any zoom and pan, and that a click on a known image pixel gives that pixel at 1×, 4× and 16×.

---

## UI-4: Known lengths

**Build**
- A tool: click both ends of a line, type its length. Accept `40`, `40.5`, `40' 6"` and `40'6` in feet, or a decimal number in metres.
- Hint for photos: "Choose a level line at roof height, such as an eave. A line on the ground gives a slightly wrong scale."
- List each length with what the drawing says it measures, such as "You entered 40 ft. It measures 39.8 ft (−0.5%)".
- Ends can be dragged later. Guide the person to a second length in another direction, and explain that this reveals a tilted photo.

**Done when:** the feet-and-inches reader has tests, including wrong input.

---

## UI-5: Drawing and correcting sections

The most important screen. Take the most care here.

**Build**
- Click corners in order. Close with a click on the first corner or Enter. Backspace removes the last corner and Escape cancels.
- **Joining:** a new corner snaps to an existing corner within 10 screen pixels and uses its id. Near an existing edge it snaps onto that edge and adds the corner to every section that uses the edge. If that edge was a section's `low_edge`, set `low_edge` to the longer half.
- Show clearly when a click will snap, before it happens. Holding Alt turns snapping off.
- Holding Shift keeps the new side at 45° steps from the previous side.
- **Correcting:** drag any corner, and every section using it follows. Drop a corner on another to join them. Arrow keys move the selected corner by 1 pixel, or 10 with Shift.
- A magnifier beside the pointer shows the image at 4× around the exact point while placing or dragging.
- Add a corner by double-clicking an edge. Delete a corner or a section with the Delete key.
- Undo and redo at least 50 steps with Ctrl+Z and Ctrl+Shift+Z.
- **Saving:** save by itself 500 ms after the last change, one request at a time. Show "Saving", "Saved" or "Not saved, trying again". Never lose changes when a request fails, and warn before closing the page with unsaved work.
- On `revision_conflict`, say that the project was changed in another tab, and offer to load that version.

Keep the drawing logic (snap, join, split, move, undo) in plain functions without React, so it can be tested directly.

**Done when**
- Tests cover joining two sections, adding a corner on a shared edge, moving a shared corner, and undoing each one.
- A Playwright test draws a gable roof as two sections and finds one ridge, not two outer edges.

---

## UI-6: Pitch and direction

**Build**
- This is its own step after drawing. Until a pitch is set, edges show their flat length, and the panel says so.
- A list of sections with pitch and area. Choosing one highlights it on the image, and the other way round.
- Select a section, then enter its pitch as rise per 12, with quick buttons from 0 to 12. Show the angle in degrees beside it.
- "Which edge does water run toward?" Click that side of the section. Draw an arrow showing the direction water flows.
- For a section without such a side, set the direction by turning the arrow (`downhill_deg`).
- Offer "Use this pitch for all sections without one". Never fill in a pitch by itself.
- Each edge shows its type and length on the image. Clicking an edge lets the person change its type or go back to the suggested one.

**Done when:** completing the gable roof shows 1 ridge, 2 eaves and 4 rakes with the right lengths.

---

## UI-7: Unclear and hidden edges

This is how the app handles shadows and trees.

**Build**
- A **Check edges** panel: "3 edges need a decision". Going through it zooms to each edge in turn, with the brighten switch at hand.
- Say why each one is listed: "This edge is in deep shadow" or "No clear line is visible here. A tree may be covering it."
- Two choices for each: **"I can see it, the line is right"** (`confirmed`) and **"It is hidden, this is my best estimate"** (`estimated`). The corners can be dragged while deciding.
- **Hidden corner tool:** the person picks two edges they can see, and the app puts the corner where those lines would meet. Mark the hidden edges as estimated. If the lines are nearly parallel (under 10°) or meet outside the image, explain and do nothing.
- Estimated edges have an open, hollow line and the word "est." on their label.
- **Moving a corner clears the decision** on the edges it touches, because the decision was about the old position. Undo brings it back.
- Any edge can be marked as estimated, including ones the check did not list. Say so in the panel: "The check can miss a border drawn along a shadow. Compare every edge with the photo."

**Done when:** a Playwright test uploads a photo with a blacked-out corner, sees the edges flagged, resolves them, and finds the estimated length in the totals.

---

## UI-8: Results and confirming

**Build**
- A panel beside the image: roof area first and largest, then flat area, squares, area with waste, lengths by type, and area by pitch. The waste percentage can be changed here.
- Where part of a number is estimated, show it beside that number: "Eave 128 ft, 24 ft of it estimated".
- A missing value shows "Not available yet" with the reason, never 0.
- List what is left to do. Clicking an item zooms to the section or edge it is about.
- **Confirm measurement** is available only when `can_confirm` is true. After confirming, show the version and date. Changing anything afterwards explains that it starts a new draft and keeps the confirmed version.
- A history list of confirmed versions with their area and date.
- A print view with the roof diagram, the numbers, and a note of which edges are estimated.

**Done when:** one Playwright test runs the whole flow: upload, two known lengths, draw a gable roof, set pitches, resolve the edges, confirm. The area must match the known answer within 1%.

---

## UI-9: Accounts

Build this right after UI-1, because the backend already needs a signed-in user. Add the test about unsaved changes when UI-5 exists.

**Build:** sign up, sign in and sign out. When a session ends during work, let the person sign in again without losing unsaved changes.

**Done when:** a test signs out in a second tab, keeps editing in the first, signs back in there, and finds the change saved.

---

## UI-10: Start from an address

Build UI-10 to UI-12 after UI-8.

**Build**
- **New project** first asks how to start: **"Find by address"** (selected) or **"Upload a photo or drawing"**. The second opens the form from UI-2.
- An address box with a Find button. Search when the person presses it or Enter, not on every letter, because the free services are not made for that. Show the matches as a list. Say when a match is only roughly placed: "This is near the address. Pick the right building in the next step."
- **Pick the building:** the photo with all building outlines on it. The one at the address is highlighted but not chosen until the person confirms it. Clicking another selects it. With the keyboard, the arrow keys go through them, and a list beside the photo names them, such as "Building 2, 60 ft away", in the units of the project.
- **"My building has no outline"** lets the person click its middle instead.
- **"Open in Google Maps"** beside the address: an ordinary link that opens Google Maps in a new tab, so the person can look at the house there. It needs no key and no Google code in the app. Build it in the browser from the longitude and latitude, with satellite view and zoom 20:

```
https://www.google.com/maps/@?api=1&map_action=map&center={lat}%2C{lon}&zoom=20&basemap=satellite
```

  Latitude comes first here. Use `target="_blank"` and `rel="noopener noreferrer"`. Put it in one small component, so UI-11 and UI-21 can use it too. It is only for looking: measuring uses the free photos, and screenshots of Google Maps must not be uploaded.
- When no free photo covers the place, say so here and offer the upload, with name and address already filled in.
- **Preparing:** after the choice, show the three steps as they happen: "Collecting photos", "Reading roof heights", "Drawing the roof". Ask the server every two seconds. The person may leave, and the project list shows "Preparing". A failure says what failed and offers "Try again".

**Done when**
- Playwright tests with saved answers cover the normal way, a rough match, a place without photos, and a source that is down.
- Leaving during the preparation and coming back shows the right state.
- A test checks the Google Maps link for one known place, with latitude and longitude in the right order. No page of the app loads anything from a Google Maps address.

---

## UI-11: Choosing the photo

**Build**
- The step **Photo** shows the picked photo large, and the others in a list beside it with their month and year.
- Say why in words, from `rating.reasons` and `border_visible`: "Picked because 94% of the roof border is visible" and "Trees over part of the roof". Never call the score accuracy.
- Clicking another photo looks at it without changing anything. **"Use this photo"** changes it. If edges were already decided, say first that those decisions will be cleared. The drawn roof stays where it is.
- Show the "Open in Google Maps" link from UI-10 under the photo list.
- The view does not move when switching, because all photos share one grid.
- Show the pixel size in plain words: "One pixel is 15 cm (6 in) on the roof. Borders cannot be placed more precisely than that."
- Say that no known length is needed: "The scale comes from the map." Offer "Check the scale with a length you know" (UI-4).
- When no photo was usable, say what is wrong with each, and offer the upload.

**Done when:** a test looks at a second photo, goes back, then uses it, and the corners are at the same positions as before.

---

## UI-12: Checking the automatic drawing

**Build**
- The **Draw** step opens with the automatic drawing in place. Say plainly: "Drawn by the app. Check every border against the photo."
- Every tool from UI-5 works on it. Nothing the person changes is ever put back by the server.
- **Move the whole roof:** drag it, or use the arrow keys, to fix a small overall shift.
- **"The borders are right"** sets `draft` to `"checked"`. Until then the measurements are shown under the label "First estimate, not checked yet", and Confirm stays closed.
- "Go back to the automatic drawing" asks first, because it replaces the person's changes.
- When there were no heights, the building outline is one section. Offer **"Split this section"**: click two points on its border, and the line between them divides it. This tool is also useful for uploads.
- In the Pitch step, mark each pitch with its source: "From roof heights, 2024" or "Entered by you". Typing a pitch changes the source.
- Show the date warnings from API-14 in plain words: "The roof heights are from 2018 and the photo is from 2024. Check that the roof was not changed in between."

**Done when:** a Playwright test starts from an address, sees a first estimate, moves one corner, says the borders are right, decides the unclear edges and confirms. The moved corner is exactly where it was put.

---

## What comes next

The screens for everything else the old app could do are in `06-ui-more.md`. Still not planned: a map of all projects.
