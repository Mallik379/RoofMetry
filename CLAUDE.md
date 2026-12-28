# Roofmetry

Roofmetry is the product name. The API is called "Roofmetry API". The database and its user stay `roof`, and API addresses start with `/api`.

React UI, Python FastAPI backend, PostgreSQL. The plan is in `docs/prompts/`. The build order is the table at the top of `docs/prompts/01-database.md` (phases 1 to 3) and `docs/prompts/04-database-more.md` (phases 4 to 7): first the database, then the backend API, then the UI.

## How we work

- Build only the module I name. Read its section, the rules at the top of that file, and for UI and API modules the "Shared contract" in `docs/prompts/02-backend-api.md`.
- For a UI module, first look at the pictures listed for it in `docs/mockups/README.md`.
- Before you write code, tell me your plan in a few plain sentences.
- A module is finished only when every point under "Done when" has a test that passes. Show me the result. If something does not work, say so.
- Then tell me in simple words how I can try it myself, and commit to git.
- Update `docs/PROGRESS.md` after each module: what is done, what is open.
- `../roof-platform` is the old code. Read it only when a module points to it. Never change it and never run it.
- No Docker until API-39. PostgreSQL, the backend and the UI run directly on this computer.
- Write the product name in only two places: the backend setting `PRODUCT_NAME` and the UI file `src/product.ts`. Everything else reads it from there.
- Customers see the name and logo of their own company inside the app. Roofmetry appears on the sign-in pages, the public website, the platform page and in emails about the account.
- Never put passwords or keys into git. They belong in `.env`.
- Never weaken or skip a test to make it pass.
