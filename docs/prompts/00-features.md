# Every feature of the old app, and where it is in the new one

I listed these from the old code, its documents and its screens. I also checked the list against every API address of the old app. "Same" means that it works as before, built again with the new design.

**This is a plan.** None of it is built yet. The prompts are in files 1 to 6, and the build order is at the top of `01-database.md` (phases 1 to 3) and `04-database-more.md` (phases 4 to 7).

## Finding and measuring the roof

| Old feature | New modules | What is better or different |
|---|---|---|
| Address search and picking the building on a photo | DB-6, API-10, UI-10 | Same flow. Buildings can also be picked with the keyboard |
| Correcting a wrong building outline | API-10, API-14, UI-5 | Corners stay where you put them. The old app moved them again |
| Outline drawn from the height data | API-13, API-14 | Becomes the suggested drawing in the editor |
| Photo taken from a fixed list of sources | API-11, API-12, UI-11 | All free photos are compared and the clearest is picked. You can change it |
| Roof faces, pitch and edges from laser heights | API-13, API-14, UI-12 | A suggestion that a person can correct on the photo |
| Quality checks with pass, hold or fail | API-7, API-14, UI-7, API-27 | Each unclear border is marked and can be settled. Nothing is a dead end |
| Finishing without a person | API-27 | A choice, off at first, with stricter conditions |
| Comparison with an older photo and a second height survey | UI-11, API-18, API-19 | Same |
| Measuring again with a corrected outline | API-6, API-8 | Results update while you drag. No new order |
| Upload of a scan and tracing with two known lengths | API-4, UI-4, UI-5 | One editor with zoom, magnifier and brightening |
| Reading PDF and DXF drawings: faces, scale, pitch, dimensions | API-24, UI-20 | Found faces are proposals in the same editor |

## Products

| Old feature | New modules | What is better or different |
|---|---|---|
| Residential roof | Files 1 to 3 | Same measurements |
| Commercial roof: levels, parapets, objects, slopes, membrane | DB-9, API-22, UI-18 | You can confirm, remove or draw parapets and objects |
| Gutters and downspouts | DB-9, API-20, UI-18 | Also for uploads. Downspouts can be moved |
| Fascia and soffit | DB-9, API-21, UI-18 | Also for uploads |
| Siding with openings | DB-9, API-21, UI-18 | Also for uploads, with a typed wall height |
| Drawing measurement (blueprint) | API-4, API-24, UI-20 | Part of every project instead of a separate product page |
| Several products for one building | API-20, UI-18 | The roof is measured once and shared |
| Several buildings (2 to 100) with one report | DB-9, API-23, UI-19 | The combined report names missing buildings |

## Results and reports

| Old feature | New modules | What is better or different |
|---|---|---|
| Table of measurements with their status | API-8, UI-8 | Beside the photo, live |
| PDF reports for each product, with 3D views, waste table and materials | DB-8, API-18, API-20 to API-23, UI-16 | Estimated borders are marked where they stand |
| Report versions and checksum | DB-8, API-18 | Same |
| Logo, colour and contact on reports | DB-8, API-17, UI-16 | With a live preview |
| Values checked on site | DB-8, API-19, UI-17 | The app also points to the border that does not fit |
| Drone photos of four sides | DB-8, API-19, UI-17 | Same |
| Outline as map data | API-18 | Also CSV and DXF |
| "±95%" beside each value | API-39 | **Changed on purpose.** It was never compared with real roofs. Accuracy comes back after that comparison |

## Customers

| Old feature | New modules | What is better or different |
|---|---|---|
| Requests from websites (leads) and orders | DB-10, API-25, UI-21 | One list instead of two |
| Form for your own website, with domain proof | DB-10, API-26, UI-22, UI-23 | Same |
| WordPress plugin | API-26, UI-22 | Same |
| Hosted request page | DB-10, API-26, UI-22, UI-23 | Same |
| Drawing upload by visitors | API-26, UI-23 | Opens in the editor with the file loaded |
| Private follow link with payment and download | API-25, UI-23 | Clearer steps |
| Customer sign-in and own orders | DB-10, API-28, UI-24 | Same |
| Sharing a measurement with a customer | API-28, UI-24 | Same |
| Prices, pay first, downloads, notification email | DB-10, API-26, UI-22 | On one page |

## Company

| Old feature | New modules | What is better or different |
|---|---|---|
| Left menu | UI-13 | Grouped, by role, and folds while measuring |
| Sign-up, sign-in, sign-out | DB-5, API-9, UI-9 | Unsaved work survives a sign-out |
| Roles, invites, team, one person in several companies | DB-7, API-15, UI-14 | Same |
| Password reset, two-step sign-in, recovery codes, sign out everywhere | DB-7, API-16, UI-15 | Same |
| Activity log | DB-7, API-15, UI-14 | Same |
| Emails | DB-7, API-16 | Tried with a real mail service before it counts as done |
| Virus scan of uploads | API-17 | Same |
| Export, erase, keeping time, closing the company | DB-13, API-36, UI-29 | Same |

## Other software

| Old feature | New modules | What is better or different |
|---|---|---|
| API keys with rights, limits and usage | DB-11, API-29, UI-25 | Same |
| Safe repeats with Idempotency-Key | DB-11, API-29 | Same |
| Signed webhooks with retries | DB-11, API-30, UI-25 | You can see deliveries and send one again |
| API documentation | API-29, UI-31 | With examples in three languages |

## Money

| Old feature | New modules | What is better or different |
|---|---|---|
| Credits, agreed prices, packs and plans | DB-12, API-31, API-32, UI-26 | Charged once per project. Corrections are free |
| Stripe and Razorpay, receipts, refunds | DB-12, API-31, API-32, UI-26 | Tried in the real test mode of each provider |
| Customers paying the company | DB-12, API-33, UI-26 | Same |
| Partners and commission | DB-12, API-34, UI-27 | Same |
| Switch to run it for free | API-31 | Free is the starting position |

## Running the platform

| Old feature | New modules | What is better or different |
|---|---|---|
| Platform page with numbers, alerts and data sources | DB-13, API-35, UI-28 | Same |
| 27 agents | DB-13, API-35, API-37 | One list of health checks. They only report |
| Operator command for staff, partners, prices and plans | API-31 | Same |
| Optional AI check of the outline | API-37, UI-30 | Shown in the editor as a suggestion you can accept or ignore |
| Protection between companies in the database | DB-14, API-38 | Same, and tested for every table |
| Numbers for monitoring, logs | API-35 | Same |
| Docker, cloud setup, backups, restore test, load test | API-39 | Same, plus the comparison with hand-measured roofs |
| Public website | UI-31 | Same pages |

## New things the old app did not have

- Borders are placed and corrected on the photo, with zoom, a magnifier and a switch to brighten shadows.
- Borders hidden by trees or shadows are marked one by one, and you decide on each.
- The app compares all free photos of a roof and picks the clearest.
- Results change while you drag a corner.

## Where each old API address went

For finding things while building.

| Old address | New module |
|---|---|
| `POST /v1/auth/register` | API-9 |
| `POST /v1/auth/login` | API-9 |
| `GET /v1/me` | API-9 |
| `GET /v1/api-keys` | API-29 |
| `POST /v1/api-keys` | API-29 |
| `DELETE /v1/api-keys/{key_id}` | API-29 |
| `GET /v1/measurements/{job_id}/geometry` | API-29 |
| `GET /v1/properties/search` | API-10 |
| `GET /v1/properties/buildings` | API-10 |
| `GET /v1/properties/aerial` | API-10 |
| `GET /v1/properties/outline` | API-13, API-14 |
| `GET /v1/coverage` | API-11 |
| `GET /healthz` | API-1 |
| `GET /v1/providers` | API-35 |
| `GET /v1/platform/stats` | API-35 |
| `GET /v1/platform/alerts` | API-35 |
| `POST /v1/platform/alerts/{alert_id}` | API-35 |
| `GET /v1/platform/providers` | API-35 |
| `GET /v1/platform/agents` | API-35 |
| `POST /v1/platform/agents/{agent_id}/run` | API-35 |
| `GET /v1/account` | API-16 |
| `POST /v1/account/second-factor` | API-16 |
| `POST /v1/account/second-factor/confirm` | API-16 |
| `POST /v1/account/second-factor/off` | API-16 |
| `PUT /v1/account/password` | API-16 |
| `POST /v1/account/sign-out-everywhere` | API-16 |
| `POST /v1/auth/forgot-password` | API-16 |
| `POST /v1/auth/reset-password` | API-16 |
| `GET /v1/company/export` | API-36 |
| `POST /v1/measurements/{job_id}/erase` | API-36 |
| `POST /v1/company/close` | API-36 |
| `POST /v1/company/keep` | API-36 |
| `GET /v1/products` | API-20 |
| `POST /v1/packages` | API-20 |
| `POST /v1/measurements` | API-2, API-10 |
| `GET /v1/measurements` | API-2 |
| `GET /v1/projects` | API-2 |
| `GET /v1/projects/{project_id}` | API-2 |
| `POST /v1/drawings` | API-2 |
| `GET /v1/measurements/{job_id}` | API-2, API-8 |
| `GET /v1/drawings/{drawing_id}/image` | API-3 |
| `GET /v1/drawings/{drawing_id}` | API-24 |
| `POST /v1/blueprint-takeoffs` | API-6, API-24 |
| `POST /v1/multi-family-projects` | API-23 |
| `GET /v1/reports/{report_id}/download` | API-18 |
| `POST /v1/measurements/{job_id}/corrections` | API-19 |
| `POST /v1/measurements/{job_id}/photos` | API-19 |
| `GET /v1/measurements/{job_id}/photos/{side}` | API-19 |
| `PUT /v1/measurements/{job_id}/customer` | API-28 |
| `GET /v1/orders` | API-28 |
| `POST /v1/orders` | API-28 |
| `POST /v1/orders/{order_id}/pay/{provider}` | API-33 |
| `POST /v1/billing/customer-charges` | API-33 |
| `GET /v1/leads` | API-25 |
| `POST /v1/leads/{lead_id}/measure` | API-25 |
| `DELETE /v1/leads/{lead_id}` | API-25 |
| `GET /v1/shop` | API-26 |
| `GET /v1/company/ordering` | API-26 |
| `PUT /v1/company/ordering` | API-26 |
| `POST /v1/hosted-page` | API-26 |
| `GET /v1/websites` | API-26 |
| `POST /v1/websites` | API-26 |
| `POST /v1/websites/{site_id}/verify` | API-26 |
| `DELETE /v1/websites/{site_id}` | API-26 |
| `GET /v1/public/pricing` | UI-31 |
| `POST /v1/public/contact` | UI-31 |
| `PUT /v1/company` | API-17 |
| `GET /v1/company/logo` | API-17 |
| `PUT /v1/company/logo` | API-17 |
| `DELETE /v1/company/logo` | API-17 |
| `GET /v1/team` | API-15 |
| `POST /v1/team/invites` | API-15 |
| `DELETE /v1/team/{user_id}` | API-15 |
| `POST /v1/auth/accept-invite` | API-15 |
| `GET /v1/audit-log` | API-15 |
| `GET /v1/partner/companies` | API-34 |
| `POST /v1/partner/companies` | API-34 |
| `GET /v1/partner/commissions` | API-34 |
| `GET /v1/webhooks` | API-30 |
| `POST /v1/webhooks` | API-30 |
| `DELETE /v1/webhooks/{hook_id}` | API-30 |
| `GET /v1/billing` | API-31 |
| `GET /v1/billing/payments/{payment_id}/receipt` | API-31 |
| `POST /v1/billing/checkout` | API-32 |
| `POST /v1/billing/subscription` | API-32 |
| `DELETE /v1/billing/subscription` | API-32 |
