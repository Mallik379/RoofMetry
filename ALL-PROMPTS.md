# Roofmetry: all prompts, step by step

One prompt for each of the 84 steps, in the right order. Do the preparation in `START-HERE.md` (Parts A and B) first.

**For every step**

1. Start a new Claude Code conversation in VS Code and choose **Plan** mode.
2. Paste the prompt of the step.
3. Read the plan and accept it.
4. Try the result yourself. If something is wrong, say so in the same conversation.
5. Go to the next step only when it works and is committed to git.

The step numbers and the module numbers differ on purpose, because some modules need another one first.

## Phase 1: database

Check in pgAdmin: open the database `roof` and look at the new tables.

### Step 1: DB-1, database setup

Before this step, the database `roof` and the `.env` file from START-HERE.md must exist.

```
Read docs/prompts/01-database.md and build only DB-1.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 2: DB-2, projects and images

```
Read docs/prompts/01-database.md and build only DB-2.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 3: DB-3, outlines (what the person drew)

```
Read docs/prompts/01-database.md and build only DB-3.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 4: DB-4, confirmed measurements (history)

```
Read docs/prompts/01-database.md and build only DB-4.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 5: DB-6, address, building and photos to choose from

```
Read docs/prompts/01-database.md and build only DB-6.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 6: DB-5, accounts

```
Read docs/prompts/01-database.md and build only DB-5.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

## Phase 2: backend API

Check at `http://localhost:8000/docs` once API-1 is done. Some modules are only calculations, so there you look at the test results.

### Step 7: API-1, app skeleton

```
Read docs/prompts/02-backend-api.md and build only API-1.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 8: API-2, projects and upload

```
Read docs/prompts/02-backend-api.md and build only API-2.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 9: API-3, serving, brightening and rating the image

```
Read docs/prompts/02-backend-api.md and build only API-3.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 10: API-4, engine part 1, scale and areas

```
Read docs/prompts/02-backend-api.md and build only API-4.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 11: API-5, engine part 2, edges

```
Read docs/prompts/02-backend-api.md and build only API-5.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 12: API-6, saving the outline

```
Read docs/prompts/02-backend-api.md and build only API-6.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 13: API-7, shadow and hidden-edge check

```
Read docs/prompts/02-backend-api.md and build only API-7.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 14: API-8, confirming

```
Read docs/prompts/02-backend-api.md and build only API-8.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 15: API-10, address search and buildings

```
Read docs/prompts/02-backend-api.md and build only API-10.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 16: API-11, collecting the photos

```
Read docs/prompts/02-backend-api.md and build only API-11.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 17: API-12, picking the best photo

```
Read docs/prompts/02-backend-api.md and build only API-12.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 18: API-13, roof heights and pitch

```
Read docs/prompts/02-backend-api.md and build only API-13.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 19: API-14, the automatic drawing

```
Read docs/prompts/02-backend-api.md and build only API-14.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 20: API-9, accounts

```
Read docs/prompts/02-backend-api.md and build only API-9.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

## Phase 3: UI

Check in the browser. Claude Code tells you the address.

### Step 21: UI-1, skeleton

```
Read docs/prompts/03-react-ui.md and build only UI-1.
Look at the pictures for UI-1 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 22: UI-9, accounts

```
Read docs/prompts/03-react-ui.md and build only UI-9.
Look at the pictures for UI-9 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 23: UI-2, project list and new project

```
Read docs/prompts/03-react-ui.md and build only UI-2.
Look at the pictures for UI-2 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 24: UI-3, image viewer

```
Read docs/prompts/03-react-ui.md and build only UI-3.
Look at the pictures for UI-3 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 25: UI-4, known lengths

```
Read docs/prompts/03-react-ui.md and build only UI-4.
Look at the pictures for UI-4 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 26: UI-5, drawing and correcting sections

```
Read docs/prompts/03-react-ui.md and build only UI-5.
Look at the pictures for UI-5 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 27: UI-6, pitch and direction

```
Read docs/prompts/03-react-ui.md and build only UI-6.
Look at the pictures for UI-6 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 28: UI-7, unclear and hidden edges

```
Read docs/prompts/03-react-ui.md and build only UI-7.
Look at the pictures for UI-7 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 29: UI-8, results and confirming

```
Read docs/prompts/03-react-ui.md and build only UI-8.
Look at the pictures for UI-8 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

**Stop here and test.** Measure 5 to 10 roofs whose real sizes you know, some with trees and shadows. Write down the differences. If the borders are not good enough, paste this before you go on:

```
I measured roofs whose real sizes I know. Differences:
Roof 1: border ..., real ..., app ...
Find the cause first and explain it. Do not change anything yet.
```

### Step 30: UI-10, start from an address

```
Read docs/prompts/03-react-ui.md and build only UI-10.
Look at the pictures for UI-10 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 31: UI-11, choosing the photo

```
Read docs/prompts/03-react-ui.md and build only UI-11.
Look at the pictures for UI-11 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 32: UI-12, checking the automatic drawing

```
Read docs/prompts/03-react-ui.md and build only UI-12.
Look at the pictures for UI-12 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

## Phase 4: database

Only start this when the borders are good enough in your own test. Check in pgAdmin.

### Step 33: DB-8, branding, reports, side photos and checked values

```
Read docs/prompts/04-database-more.md and build only DB-8.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 34: DB-9, gutters, fascia, siding, commercial and several buildings

```
Read docs/prompts/04-database-more.md and build only DB-9.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 35: DB-10, customer requests, websites and prices

```
Read docs/prompts/04-database-more.md and build only DB-10.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 36: DB-11, API keys, webhooks and usage

```
Read docs/prompts/04-database-more.md and build only DB-11.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 37: DB-12, credits, payments and partners

Skip this step until you want to charge money.

```
Read docs/prompts/04-database-more.md and build only DB-12.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 38: DB-13, health checks, alerts and data keeping

```
Read docs/prompts/04-database-more.md and build only DB-13.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 39: DB-7, people, roles, sign-in and email

Sign-in does not work after this step until API-15 is done. Build API-15 directly afterwards.

```
Read docs/prompts/04-database-more.md and build only DB-7.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

## Phase 5: backend API

Check at `http://localhost:8000/docs`.

### Step 40: API-15, team and roles

```
Read docs/prompts/05-backend-more.md and build only API-15.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 41: API-16, email, password reset and two-step sign-in

```
Read docs/prompts/05-backend-more.md and build only API-16.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 42: API-17, branding and safe uploads

```
Read docs/prompts/05-backend-more.md and build only API-17.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 43: API-18, the roof report as a PDF

```
Read docs/prompts/05-backend-more.md and build only API-18.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 44: API-19, side photos, values checked on site, second survey

```
Read docs/prompts/05-backend-more.md and build only API-19.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 45: API-20, extra products, and gutters

```
Read docs/prompts/05-backend-more.md and build only API-20.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 46: API-21, fascia, soffit and siding

```
Read docs/prompts/05-backend-more.md and build only API-21.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 47: API-22, commercial roofs

```
Read docs/prompts/05-backend-more.md and build only API-22.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 48: API-23, several buildings in one job

```
Read docs/prompts/05-backend-more.md and build only API-23.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 49: API-24, reading drawings

```
Read docs/prompts/05-backend-more.md and build only API-24.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 50: API-25, customer requests

```
Read docs/prompts/05-backend-more.md and build only API-25.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 51: API-26, request page and website form

```
Read docs/prompts/05-backend-more.md and build only API-26.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 52: API-27, automatic results

```
Read docs/prompts/05-backend-more.md and build only API-27.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 53: API-28, customer accounts and sharing

```
Read docs/prompts/05-backend-more.md and build only API-28.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 54: API-29, API for other software

```
Read docs/prompts/05-backend-more.md and build only API-29.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 55: API-30, webhooks

```
Read docs/prompts/05-backend-more.md and build only API-30.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 56: API-31, credits and receipts

Skip this step until you want to charge money.

```
Read docs/prompts/05-backend-more.md and build only API-31.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 57: API-32, paying the platform with Stripe and Razorpay

Skip this step until you want to charge money.

```
Read docs/prompts/05-backend-more.md and build only API-32.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 58: API-33, customers paying the company

Skip this step until you want to charge money.

```
Read docs/prompts/05-backend-more.md and build only API-33.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 59: API-34, partners

Skip this step until you want to charge money.

```
Read docs/prompts/05-backend-more.md and build only API-34.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 60: API-35, platform page and health checks

```
Read docs/prompts/05-backend-more.md and build only API-35.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 61: API-36, your data

```
Read docs/prompts/05-backend-more.md and build only API-36.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 62: API-37, optional AI check of the borders

```
Read docs/prompts/05-backend-more.md and build only API-37.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

## Phase 6: UI

Check in the browser.

### Step 63: UI-13, left menu

```
Read docs/prompts/06-ui-more.md and build only UI-13.
Look at the pictures for UI-13 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 64: UI-14, team

```
Read docs/prompts/06-ui-more.md and build only UI-14.
Look at the pictures for UI-14 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 65: UI-15, your account

```
Read docs/prompts/06-ui-more.md and build only UI-15.
Look at the pictures for UI-15 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 66: UI-16, branding and report

```
Read docs/prompts/06-ui-more.md and build only UI-16.
Look at the pictures for UI-16 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 67: UI-17, side photos and values checked on site

```
Read docs/prompts/06-ui-more.md and build only UI-17.
Look at the pictures for UI-17 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 68: UI-18, gutters, fascia, siding and commercial

```
Read docs/prompts/06-ui-more.md and build only UI-18.
Look at the pictures for UI-18 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 69: UI-19, several buildings

```
Read docs/prompts/06-ui-more.md and build only UI-19.
Look at the pictures for UI-19 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 70: UI-20, reading a drawing

```
Read docs/prompts/06-ui-more.md and build only UI-20.
Look at the pictures for UI-20 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 71: UI-21, requests

```
Read docs/prompts/06-ui-more.md and build only UI-21.
Look at the pictures for UI-21 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 72: UI-22, request page, website and prices

```
Read docs/prompts/06-ui-more.md and build only UI-22.
Look at the pictures for UI-22 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 73: UI-23, pages for visitors

```
Read docs/prompts/06-ui-more.md and build only UI-23.
Look at the pictures for UI-23 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 74: UI-24, customer area

```
Read docs/prompts/06-ui-more.md and build only UI-24.
Look at the pictures for UI-24 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 75: UI-25, API keys and webhooks

```
Read docs/prompts/06-ui-more.md and build only UI-25.
Look at the pictures for UI-25 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 76: UI-26, billing

Skip this step until you want to charge money.

```
Read docs/prompts/06-ui-more.md and build only UI-26.
Look at the pictures for UI-26 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 77: UI-27, partner page

Skip this step until you want to charge money.

```
Read docs/prompts/06-ui-more.md and build only UI-27.
Look at the pictures for UI-27 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 78: UI-28, platform page

```
Read docs/prompts/06-ui-more.md and build only UI-28.
Look at the pictures for UI-28 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 79: UI-29, your data

```
Read docs/prompts/06-ui-more.md and build only UI-29.
Look at the pictures for UI-29 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 80: UI-30, second look by AI

```
Read docs/prompts/06-ui-more.md and build only UI-30.
Look at the pictures for UI-30 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 81: UI-31, public website

```
Read docs/prompts/06-ui-more.md and build only UI-31.
Look at the pictures for UI-31 in docs/mockups/README.md first.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

## Phase 7: going live

Finish this before any company other than your own stores data.

### Step 82: DB-14, protection between companies

```
Read docs/prompts/04-database-more.md and build only DB-14.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 83: API-38, protection between companies and hardening

```
Read docs/prompts/05-backend-more.md and build only API-38.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

### Step 84: API-39, going live

Docker comes in here for the first time.

```
Read docs/prompts/05-backend-more.md and build only API-39.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```
