# Prompt 5 of 6: backend API, part 2

For Claude Code. This file continues `02-backend-api.md`. Its rules and its shared contract apply here too. Build **only the module I name**, for example "Build API-18". Stop after each module, show me what you tested, and commit to git. The build order for part 2 is at the top of `04-database-more.md`.

## What part 2 does better than the old app

| Old app | New app |
|---|---|
| A finished report could only get new numbers typed in. A wrong border stayed wrong | Correct the border, confirm again, and every report and takeoff follows |
| A roof "on hold" was a dead end | It opens in the editor, where a person can finish it |
| Gutters, fascia, siding and commercial measured the roof again each time | All of them use the one confirmed roof |
| Those products needed laser heights | They also work for an uploaded photo or drawing. What heights would give, a person can type |
| Two editors: one for addresses, one for drawings | One editor for everything |
| An upload that needed a person ended as a new order | It goes straight into the editor with the file already loaded |
| 27 "agents", mostly simple checks | One list of health checks and one list of open alerts |
| Payments, email and the virus scan were never tried with a real provider | Each has a test with the provider's own test mode before it is switched on |

## Extra rules for part 2

- **A confirmed measurement is the only source** for reports, takeoffs, customer results and webhooks. A draft never leaves the company.
- Every private link and key uses at least 32 random bytes, is shown once, and is stored only as a hash.
- Everything that talks to another company's service sits behind one small interface, has a stand-in for tests, and is **off until its key is set**. Read the service's current documentation before you build it.
- Background work uses the worker and the "take the next job" pattern from API-11: `FOR UPDATE SKIP LOCKED`, a few attempts with longer and longer pauses. No Redis or message queue is needed.
- The new app starts empty. Nothing is copied from the old database.
- In the examples, "the test roof" is the 10 × 8 m gable roof from the shared contract: 6/12, two eaves of 10 m, four rakes.

## Who may do what

| | Owner | Manager | Staff | Customer | Partner |
|---|---|---|---|---|---|
| Projects, drawing, confirming, reports | yes | yes | yes | no | no |
| Customer requests | yes | yes | yes | own only | no |
| Websites, prices, team, branding | yes | yes | no | no | no |
| API keys, billing, export, erase, close | yes | no | no | no | no |
| Own orders and own reports | no | no | no | yes | no |
| Usage counts and commission of its companies | no | no | no | no | yes |

The platform roles `admin` and `super_admin` see the platform page. They do not see any company's projects.

---

## API-15: Team and roles

**Build**
- One function `require(role, …)` used by every route, following the table above.
- `GET /api/team`, `POST /api/team/invites`, `DELETE /api/team/invites/{id}`, `PUT /api/team/{user_id}` (change the role) and `DELETE /api/team/{user_id}`.
- An invite link works once, for 7 days. Somebody who already has an account accepts it with their existing password.
- `GET /api/companies` and `POST /api/session/company` list a person's companies and switch between them.
- Write important actions to `audit_log`: sign-in, invites, role changes, confirming, deleting, exports, keys, payments. `GET /api/audit` shows them to the owner. Never log a password, a key or a private link.

**Done when**
- A test calls every route with every role and compares the answer with the table. A new route without a rule makes the test fail.
- The last owner of a company cannot be removed or demoted.

---

## API-16: Email, password reset and two-step sign-in

**Build**
- `send_email()` puts a row in `emails` in the same transaction as the change it belongs to. The worker sends it by SMTP. Without SMTP settings, the message is written to a local folder for development.
- Forgotten password: a link that works once, for 30 minutes. The answer is the same whether the account exists or not. Afterwards all sessions of that person end.
- Change the password with the old one. Sign out everywhere.
- Two-step sign-in with an authenticator app (TOTP). The app lists it under the product name. Each code works once. Give 10 recovery codes, each of which works once.
- Limit wrong sign-ins per account and per address. Passwords have at least 12 characters.

**Done when**
- The same code or recovery code used twice is refused.
- A password reset does not switch the two-step sign-in off.

---

## API-17: Branding and safe uploads

**Build**
- `GET` and `PUT /api/company`: name, colour, contact line. `PUT` and `DELETE /api/company/logo`: decode the picture and save it again, so nothing else in the file survives.
- Scan every uploaded file for viruses with ClamAV when it is configured. If a scanner is configured but does not answer, refuse the upload.
- Material settings per company, stored with the company: bundles per square 3, underlayment 1,000 sq ft per roll, cap 31 ft per bundle, starter 105 ft per bundle, ice and water barrier 66.7 ft per roll, drip edge 10 ft per piece. Add the column in this module.

**Done when:** the harmless EICAR test file is refused with a clear message when ClamAV runs.

---

## API-18: The roof report as a PDF

Use ReportLab. `reports/residential.py` and `reports/views.py` in the old code show the layout. I also have an old sample report as a PDF. Ask me for it.

**Build**
- `POST /api/projects/{id}/reports` with `{"product": "roof"}` makes the next version from the newest confirmed measurement. `GET …/reports` lists them. `GET /api/reports/{id}/download` returns the PDF.
- Pages:
  1. **Cover:** logo, name, address, customer, roof picture, total area, squares, main pitch, and a waste table for 0, 5, 10, 12, 15, 17 and 20%.
  2. **Photo** with the confirmed borders on it, its date and credit line.
  3. **Lengths**, 4. **Pitch**, 5. **Areas:** one drawing each, with a legend that also works in black and white.
  6. **3D views** from four sides, when the roof's heights or pitches allow it.
  7. **Side photos**, when there are any (API-19).
  8. **Materials** for each waste level, rounded up to whole units and marked as estimated. Waste changes what covers area. It does not change lengths. Under 4/12 add a second quantity with doubled underlayment.
  9. **An older photo** of the same roof, when one exists, to show changes.
  10. **How this was measured:** photo and height sources with dates, who confirmed it and when, which borders are estimated, and the values checked on site.
- Every estimated length is marked where it stands, not only on the last page.
- A new confirmation or checked value makes a new version. Old versions stay.
- Also offer the measurement as JSON, CSV, GeoJSON (address projects) and DXF.
- State no accuracy percentage. The old report printed a "±95%" for each value that had never been compared with real roofs.

**Done when**
- For the test roof with 10% waste the materials are 32 bundles, 2 rolls of underlayment, 2 bundles of cap, 2 of starter, 1 roll of ice and water barrier and 13 pieces of drip edge.
- An unconfirmed project cannot make a report.
- I have looked at the PDF of a simple and of a complicated roof, page by page.

---

## API-19: Side photos, values checked on site, second survey

**Build**
- `PUT`, `GET` and `DELETE /api/projects/{id}/side-photos/{side}`: up to 25 MB, with the date if known. Turn the photo the right way up, then remove hidden data such as the location.
- `POST /api/projects/{id}/checked-values` with `{"key", "value", "unit", "note"}`. It stores what was calculated beside what was measured. Later reports show both.
- When a checked length differs from a border by more than 2%, add the issue `site_check_differs` (warning) that names the border, so the person can correct the drawing. The number alone never changes the drawing.
- When a second free height survey covers the roof, compare the pitch and height of each section with it. Report `surveys_disagree` (warning) above 1/12 or 0.3 m.

**Done when:** a photo with a location in it no longer has one after the upload.

---

## API-20: Extra products, and gutters

**Build**
- `PUT /api/projects/{id}/takeoffs/{product}` with the options calculates from the newest confirmed measurement and stores the result. `GET` returns it. When the roof is confirmed again, calculate every takeoff again with the same options.
- Results use one shape: `{"lines": [{"key", "label", "value", "unit", "status", "how"}], "drawing": …, "issues": []}`. `status` is `calculated`, `proposed`, `estimated` or `unavailable`.
- Each product has its own PDF through `POST /api/projects/{id}/reports`, using the page parts from API-18.
- **Gutters.** Join eaves that meet into runs. Give the length per run, inside and outside corners (a turn of more than 15°), and 2 end caps per open run. An eave that slopes more than 15% gets a warning.
- Downspouts: one per 40 ft (option, 10 to 80). With a design rainfall in inches per hour, also `drained area in sq ft ÷ (opening × 1200 ÷ rainfall)`, rounded up. The opening is 6 sq in for 2×3 and 12 for 3×4. Use the larger number and say which rule set it. Mark it `proposed`.
- The drained area is the flat area of the sections above the eave. Multiply it by 1.0 below 3.5/12, 1.05 below 5.5, 1.1 below 8.5, 1.2 below 11.5, and 1.3 above.
- A person may move, add or remove a downspout on the drawing. The old app could not do this.

**Done when**
- The test roof gives two runs, 65.6 ft, 4 end caps and 2 downspouts. At 20 in/hr with 2×3 downspouts it gives 4.
- An L-shaped hip roof gives one closed run with 1 inside corner, 5 outside corners and no end caps.

---

## API-21: Fascia, soffit and siding

**Build**
- **Fascia.** Level edges plus rakes along the slope. Boards = length with waste ÷ board length, rounded up (16 ft and 10% unless changed). The face area needs the board height, and the soffit area needs the overhang at eaves and rakes. Without them the value is `unavailable`, never zero.
- **Siding.** Wall area by side: north, east, south, west. The wall height comes from the height data, or from one typed eave height. Gable walls get the triangle too. For an upload, ask which way is north; without an answer, list walls by letter.
- Openings: side, width, height and count. Net area = gross less openings. More than 80% of a wall as openings is a blocker for this takeoff.
- Every siding value is `estimated`, because walls are placed under the roof edge. When the ground falls more than 2 m around the house, ask for a check on site.

**Done when**
- The test roof gives 124.3 ft of fascia and 9 boards.
- With an eave height of 3 m, the test roof has 124 m² of wall: 60 m² below the eaves and 64 m² on the two gable ends.

---

## API-22: Commercial roofs

**Build**
- Group sections that touch into levels, and give the area and the height above ground for each.
- Low-slope area: everything under 2/12. Show the fall in inches per foot and its direction, and mark parts under 1/4 inch per foot.
- **Parapets:** propose roof edges where the heights show a wall 0.2 to 2.5 m above the roof along at least 60% of the edge. **Rooftop objects:** propose groups of points 0.35 to 8 m above the roof. The thresholds are in `roofengine/commercial.py`.
- A person confirms, removes or draws parapets and objects on the photo. Without height data they are drawn by hand. Drains are marked by hand, because no free source shows them.
- Membrane: low-slope area + parapet length × height + curbs around objects (0.2 m high), with waste.
- Show an info when objects cover more than 25% of the roof. Test the editor and the engine with 300 sections and a 40,000 m² roof.

**Done when:** a flat 40 × 25 m test roof with a 1 m parapet all around and no objects gives 1,000 m² of field, 130 m² of parapet and 1,243 m² of membrane with 10% waste.

---

## API-23: Several buildings in one job

**Build**
- `POST /api/groups` with a name, an address and 2 to 100 buildings, each with a label. Buildings can be picked on the photo (API-10) or added as uploads. `GET /api/groups` and `GET /api/groups/{id}` show the state of each building.
- Each building is an ordinary project. One that fails or needs work does not stop the others.
- A combined PDF: totals, one line per building, then a page per building. It says which buildings are missing.

**Done when:** a group of three with one unconfirmed building makes a report with two buildings and names the third as missing.

---

## API-24: Reading drawings

For PDFs that contain real lines, and for DXF files. Start from the ideas in `roofengine/blueprint.py`. Use `pdfplumber` for PDF and `ezdxf` for DXF. DWG is refused with advice to save it as DXF.

**Build**
- Find closed faces, the written scale, pitches and written dimensions. Read files in a separate process with a time and memory limit.
- Show them as **proposals** in the ordinary editor: faces the person can click to add as sections, pitches beside them, and the scale found with the words it came from.
- A person confirms the scale. Compare it with the written dimensions, and warn when fewer than half of them agree.
- Scans and photos of drawings keep the way from API-4: two known lengths in different directions.

**Done when**
- The old test drawings give the same faces, scale and pitches as the old reader.
- A damaged or hostile file ends in a clear message, never in a hanging worker.

---

## API-25: Customer requests

A request is what a customer sends. It replaces "leads" and "orders" of the old app, which were the same thing under two names.

**Build**
- `GET /api/requests` with filters for new, waiting for payment, in work and done. `POST /api/requests/{id}/start` creates the project, with address, building and file already filled in. `DELETE` erases the person's details and keeps an empty row for the count.
- A request can hold several products. All use the same roof.
- **Follow link:** `/o/{token}` shows the customer what they asked for, the state in plain words, the price, and the report when it is ready and the company allows downloads. Whoever has the link can see it, so say that on the page and in the email.
- Emails: to the company for a new request, to the customer when it was received and when it is done.
- Rate limits per address and per company, and a hidden field against simple robots.

**Done when:** the follow page never shows a draft measurement, an internal note or a name from the team.

---

## API-26: Request page and website form

**Build**
- **Hosted page:** `/r/{slug}` with the company's name, logo and colour, for companies without a website.
- **Website form:** one script tag puts the form on the company's own site in an iframe. The domain is proved with a small file at `/.well-known/`, checked again every day, and switched off after 3 failed days. Fetch that file safely: public addresses only, no redirects to private ones.
- **WordPress plugin** with the shortcode `[roof_measurement]`, as in `integrations/wordpress`.
- The form: address or drawing (10 MB), pick the building, correct its outline, choose products, contact, consent, and the price when there is one.
- Settings: which products are offered, prices per product, whether customers pay first, and whether they may download reports.

**Done when**
- The form works on a test page from another domain and is refused on a domain that is not registered.
- A robot that sends 100 requests is slowed down, and a second visitor is not.

---

## API-27: Automatic results

The old app finished measurements without a person. That was its main strength in speed and its main weakness in borders. Here it is a choice that is **off** at first.

**Build**
- `auto_prepare` on a website: a new request creates its project and the automatic drawing at once, so it only needs checking.
- `auto_confirm` on the company: the worker may confirm by itself, but only when all of this is true: height data and a usable photo exist, no blocker other than `draft_unchecked`, no border is unclear, the building is aligned, at most 5% of the roof is under trees, the heights are at most 6 years old, and photo and heights are at most 2 years apart. Keep these limits in one place, together with the checks ported from `roofengine/gates.py` and `pipeline.py`.
- Such a measurement has `automatic = true` and no `confirmed_by`. The report says on its first page: "Automatic. Not checked by a person."
- Everything else waits for a person, with the reasons listed. Nothing is refused for good.
- Allow a company to switch this on only after the comparison with hand-measured roofs in API-39 exists.

**Done when:** each condition has a test that breaks only this one and finds the project waiting for a person.

---

## API-28: Customer accounts and sharing

**Build**
- A signed-in customer can send a request, see their own requests and download their own reports.
- `PUT /api/projects/{id}/customer` shares a project with a customer of the company, or stops sharing it.
- A visitor who sent requests before can link them to a new account after proving the email address.

**Done when:** a customer who changes an id in the address bar gets `404` for everything that is not theirs.

---

## API-29: API for other software

**Build**
- Keys that start with `rk_`, with the rights `projects:read`, `projects:write` and `address:read`. Shown once. A key never has more rights than the person who made it, and it stops when that person leaves.
- The same routes as the UI, under `/api/v1`: search an address, list buildings, order a measurement, read its state and result, download reports and geometry, upload a drawing, takeoffs, groups. An order from the API waits for a person to confirm unless API-27 is on.
- `Idempotency-Key`: the same key with the same content returns the first answer. With other content it is a `409`.
- Limits per key with `429` and `Retry-After`, and a count per day.
- A documentation page made from OpenAPI, with a short guide and examples in curl, Python and JavaScript.

**Done when:** two identical orders sent at the same moment create one project.

---

## API-30: Webhooks

**Build**
- Events: `project.needs_review`, `measurement.confirmed`, `project.failed`, `group.finished`, `request.created`. The second replaces the old `measurement.completed`, the first the old `measurement.hold`.
- Sign with HMAC-SHA256 in the header `t=…,v1=…`. Retry up to 6 times with longer and longer pauses. Show the last deliveries and allow sending one again.
- Only public HTTPS addresses. Check the address again at the moment of sending, and do not follow redirects.
- The secret is needed for signing, so it cannot be hashed. Derive it from the endpoint's id and a server key, and show it once.

**Done when:** an address that points to `127.0.0.1`, a private network or a cloud metadata address is refused, also when its DNS changes after it was added.

---

## API-31: Credits and receipts

Billing has one switch, `BILLING_ENABLED`, and it is **off**. While it is off, everything is free and no screen mentions credits.

**Build**
- A price in credits per product: a list price and, if wanted, an agreed price per company.
- **Charge once**, when a project's roof is confirmed for the first time. Correcting and confirming again is free. An extra product is charged at its first report. Trying something out costs nothing, so there is nothing to give back.
- Take credits with a lock on the company row, so two confirmations at once cannot spend the same credit.
- Receipts as PDF with a running number. An operator can grant and refund with a reason.
- An operator command, like the old `app/operator.py`, for staff, partners, prices, packs, plans and payment accounts.

**Done when:** 20 confirmations at once with 10 credits give exactly 10 charges.

---

## API-32: Paying the platform with Stripe and Razorpay

**Build**
- One interface `PaymentProvider` with two versions. Both use the provider's own payment page, so card numbers never reach the app.
- Credit packs once, and plans that add credits every month or year. Cancelling works at the end of the paid period, and credits stay.
- **Only the provider's signed webhook adds credits**, never the page a person returns to. Store each event once. Compare amount and currency with what was ordered, and open an alert if they differ.
- Refunds take the credits back and correct the partner's commission.

**Done when**
- Tests cover the same event twice, events in the wrong order, a wrong signature and a wrong amount.
- One payment, one renewal and one refund went through in the real test mode of each provider I use.

---

## API-33: Customers paying the company

**Build**
- Each company connects its own Stripe or Razorpay account. The money goes there, not to the platform.
- A request with "pay first" starts after the payment is confirmed. The price was fixed when the request was sent.
- A company can also send a payment link for one project.

**Done when:** a payment for company A can never mark a request of company B as paid.

---

## API-34: Partners

**Build**
- A partner adds companies, and sees per company only the number of measurements and the commission. No addresses, customers or results.
- Commission is a share in hundredths of a percent, stored with each payment. Its state is due, settled, reversed or owed back. Settling happens outside the app and is recorded by an operator.

**Done when:** a partner's answers contain no address, customer name or project id.

---

## API-35: Platform page and health checks

**Build**
- `GET /api/platform/…` for platform staff with two-step sign-in: numbers of companies and measurements, waiting jobs, state of every photo and height source, alerts and last checks.
- Checks that run by themselves, using `schedules`: data sources answer, jobs are not stuck, emails and webhooks go out, storage and database have room, backups are fresh, payments and ledger agree, websites still verified, old data is removed.
- A failed check opens one alert. A person closes it as noted, approved or rejected, with a note. **Checks only report. They never change a measurement or a price.**
- Prometheus numbers at an internal address, and logs as JSON without personal data.

**Done when:** switching off one photo source opens one alert, and a second failure does not open another.

---

## API-36: Your data

**Build**
- Export everything of a company as a ZIP: JSON plus files. Make it in the background, and send a link that works for 7 days.
- Erase one project with files, reports and customer details after the owner's password.
- Keep data for a chosen time, 30 to 3,650 days, or without a limit.
- Close the company: everything is erased after 30 days, and the owner can change their mind until then.

**Done when:** after erasing, a search through all tables and the file storage for the project id and the customer's email finds nothing except entries the books need.

---

## API-37: Optional AI check of the borders

**Build**
- A person can press "Ask for a second look". The photo of the roof and the drawn borders go to the AI service the operator configured (Claude, OpenAI or Gemini). **No address and no customer name is sent.**
- The answer lists borders that look wrong, with a reason and, if possible, a suggested line. It is shown as a suggestion. It never moves a corner and never confirms.
- Store each check: `ai_checks` with project, revision, answer, cost and what the person did with it. Add the table in this module. Limit the number per company and day.

**Done when:** a test with a stand-in shows that an answer outside the agreed shape is thrown away, and that the outline is the same before and after.

---

## API-38: Protection between companies and hardening

**Build:** DB-14 in the app, security headers, a content security policy, cookies with `Secure`, `HttpOnly` and `SameSite`, protection against cross-site requests, size limits on every body, and automatic checks of libraries for known weaknesses.

**Done when:** the same tests as before all pass with the app's own database login, and a test with a forgotten company check still shows no foreign data.

---

## API-39: Going live

**Build**
- This is the first module that uses Docker. Make images for the API, the worker and the frontend, and a compose file that starts everything with PostgreSQL 16. Explain how I copy my existing data into it. File storage in an S3-compatible service behind the interface from API-2.
- Infrastructure as code for the provider I choose. The old `infra` folder is an example for AWS.
- Daily backups, and a drill that restores one into an empty database and compares counts.
- A load test for the editor's save and for the workers.
- **The comparison that the old app never had:** a list of real roofs measured by hand, and a script that compares areas, lengths and pitches, separately for clear roofs and for roofs with shadows or trees. Show accuracy to customers only from this list.

**Done when:** a restored backup opens in the app, and I have the comparison for at least 20 real roofs.
