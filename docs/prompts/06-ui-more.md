# Prompt 6 of 6: React UI, part 2

For Claude Code. This file continues `03-react-ui.md`. Its rules apply here too. Build **only the module I name**, for example "Build UI-18". Stop after each module, show me a screenshot, and commit to git. The build order for part 2 is at the top of `04-database-more.md`. The mockups show how each screen should look.

## What part 2 does better than the old screens

| Old app | New app |
|---|---|
| A flat list of up to 15 menu items | The same places in four groups, and only what the person's role needs |
| "New measurement" and "Blueprint" were two different ways with two editors | One "New project" button and one editor |
| Each product was a separate order with its own form | Tabs on the project: Roof, Gutters, Fascia, Siding, Commercial, Report |
| Requests, orders and measurements were three lists | Requests from customers in one list, projects in the other |
| Settings were spread over several pages | One place for settings, with a page for each topic |

---

## UI-13: Left menu

**Build**

| Group | Items | Who sees it |
|---|---|---|
| (top) | Company name with a switcher, **New project** button | Owner, manager, staff |
| Work | Projects, Requests | Owner, manager, staff |
| Customers | Request page, Prices | Owner, manager |
| Company | Team, Branding, Billing, API, Your data | Owner. Manager sees Team and Branding |
| Partner | Companies and commission | Partner |
| Platform | Overview, Alerts, Data sources | Platform staff |
| (bottom) | Your account, Sign out | Everyone |

- A customer sees only My requests, New request and Your account.
- An item appears when its module is built. Do not show items that lead nowhere.
- Requests shows how many are new.
- In the editor the menu folds to a narrow bar with icons, so the photo keeps its room. Each icon has a name for screen readers and a tooltip. The person can fold or open it anywhere, and the app remembers it.
- On a phone it opens from a menu button.

**Done when:** a test signs in with each role and compares the visible items with the table, and the whole menu works with the keyboard.

---

## UI-14: Team

**Build:** members with role and last sign-in, inviting by email, open invites, changing a role, removing somebody after a question that names them, and the activity log for the owner with a filter.

**Done when:** the last owner cannot be removed, and the page says why.

---

## UI-15: Your account

**Build:** change the password, turn on two-step sign-in with a QR code and a first code to prove it works, show the recovery codes once with "Copy" and "Print", sign out everywhere. Also the pages for a forgotten password, a new password and accepting an invite.

**Done when:** Playwright tests cover sign-in with a code, with a recovery code, and after a password reset.

---

## UI-16: Branding and report

**Build**
- **Branding:** logo, colour, contact line and material settings, with a live preview of the report cover. Warn when the colour is too light for white text.
- **Report** tab on the project: which products to include, the waste to highlight, "Make report", a preview, and all versions with date and reason. Downloads as PDF, CSV, JSON, GeoJSON and DXF.
- Before the roof is confirmed, the tab says what is missing and links to it.

**Done when:** after a correction the tab says that the last report is out of date, and offers a new one.

---

## UI-17: Side photos and values checked on site

**Build**
- Four places for photos, north, east, south and west, with drop, preview and date.
- In the results, each number has "Checked on site": the value, the unit and a note. Afterwards both numbers stand side by side.
- When a checked length does not fit the drawing: "Your site value is 1 ft 2 in longer. Correct this border?" with a link that zooms to it.

**Done when:** a person can enter feet and inches such as 32' 6", and a wrong entry explains the expected form.

---

## UI-18: Gutters, fascia, siding and commercial

**Build**
- One tab per product. The options are on the left, the drawing in the middle and the numbers on the right, all updating together.
- **Gutters:** runs on the drawing with corners, end caps and downspouts. Downspouts can be dragged along the eave, added and removed.
- **Fascia:** level and rake lines, with fields for board length, board height and overhang.
- **Siding:** four simple wall drawings with typed openings per side.
- **Commercial:** levels in shades with height, low-slope parts with fall arrows, parapets and rooftop objects to confirm, remove or draw, and drains to place.
- Every value shows whether it is calculated, proposed, estimated or unavailable, in words. An unavailable value says what to enter to get it.

**Done when:** changing the roof border, then confirming, updates every product tab with the options kept.

---

## UI-19: Several buildings

**Build:** a third way under New project, "Several buildings": click them on the photo in order and name them, or add files. The job page lists all buildings with picture, state and area, the totals, and "Make combined report". From a building's editor, "Next building" goes on without the list.

**Done when:** 20 buildings can be picked and named with the keyboard alone.

---

## UI-20: Reading a drawing

**Build:** after uploading a PDF with lines or a DXF, show the found faces lightly on the drawing. A click adds one as a section, and "Add all" adds them all. The found scale stands on top with the words it came from: "Scale found: 1/8" = 1'-0". Is this right?" Found pitches are proposed beside each face.

**Done when:** a person can ignore every proposal and draw by hand, and a scan without lines goes straight to setting the scale.

---

## UI-21: Requests

**Build:** the list with customer, address, products, state, price and age, with filters. A request opens beside the list with contact, note, file, small aerial photo and the "Open in Google Maps" link from UI-10. Actions: "Start measuring", "Open project", "Copy follow link", "Erase".

**Done when:** starting a request opens the editor with nothing to type again.

---

## UI-22: Request page, website and prices

**Build**
- **Request page:** address of the hosted page with "Copy" and "Preview". Below it, the company's websites with their state, the steps to prove a domain, the script tag, and the WordPress plugin.
- **Prices:** price per product, currency, customers pay first, customers may download reports, email for new requests, prepare the drawing automatically, and automatic results with a plain warning of what it means.

**Done when:** an unverified website says exactly which step is missing.

---

## UI-23: Pages for visitors

**Build**
- The request form in three steps: Address or drawing, Your building, Your details. It uses the company's logo and colour, works well on a phone, and is the same for the hosted page and the website form.
- The follow page: what was asked, where it stands in four steps (Received, Paid when needed, Being measured, Ready), pay button and download.

**Done when:** the form works at 320 px width, with the keyboard, and with a screen reader.

---

## UI-24: Customer area

**Build:** My requests with state and download, New request with the same form as UI-23, and the account page. On a project, staff get "Share with a customer".

**Done when:** a customer never sees a menu item or button that answers "not allowed".

---

## UI-25: API keys and webhooks

**Build:** keys with name, rights, last use, "Create" and "Stop". The new key is shown once with "Copy". Webhook addresses with their last deliveries, "Send test" and "Send again". Calls per day as a small chart. A link to the documentation.

**Done when:** leaving the page after creating a key asks whether it was copied.

---

## UI-26: Billing

Only visible when billing is switched on.

**Build:** the balance, what each product costs, packs, plans, the current plan with "Cancel at the end of the period", every credit movement with a link to its project, and receipts. For companies that charge customers: connected account, payments and "Send payment link".

**Done when:** after coming back from the payment page the screen waits for the confirmation, and does not claim success before it.

---

## UI-27: Partner page

**Build:** the partner's companies with number of measurements, "Add company", and commission by state with totals per currency.

**Done when:** nothing on the page names an address or a customer.

---

## UI-28: Platform page

**Build:** numbers on top, then open alerts with "Noted", "Approve", "Reject" and a note, the state of each photo and height source with its last check, and the checks with "Run now".

**Done when:** each alert says what happened, since when, and what to do.

---

## UI-29: Your data

**Build:** export with progress and download, how long to keep projects, and closing the company with the date on which everything is erased and "Keep the company" until then. Erasing asks for the password.

**Done when:** each dangerous button names what will be lost before it does anything.

---

## UI-30: Second look by AI

Only visible when an AI service is configured.

**Build:** "Ask for a second look" in the step Check edges. Doubtful borders get a mark with the reason. Each has "Show suggestion", "Use it" and "Keep mine". Say before the first use that the photo goes to an outside service.

**Done when:** no corner moves without a click on "Use it".

---

## UI-31: Public website

**Build:** home, a page per product, prices, partners, API, documentation, contact, and links to sign up and sign in. Render these pages to plain HTML when building, so search engines can read them. Show prices only when billing is on. Claim only what the comparison in API-39 supports, and use pictures I have the right to use.

**Done when:** Lighthouse gives at least 90 for performance, accessibility and search on every page.
