# Progress

## Where things are

- Backend code: `roofmetry_API/` (the plan calls this `backend/`). Its `.env` holds `DATABASE_URL`; `.env.example` shows the shape without the password.
- Database: `roofmetry` (the plan says `roof`; `.env` points to `roofmetry`). User `roof`. PostgreSQL 18.6 on this computer.
- Migrations: `roofmetry_API/migrations/` (Alembic). Models: `roofmetry_API/app/models.py`.
- `roofmetry_db/` and `roofmetry_UI/` are empty for now.
- If `uv` cannot download packages ("invalid peer certificate"), add `--system-certs`, e.g. `uv sync --system-certs`.

## Done

### DB-1: Database setup
- `uv` project with SQLAlchemy 2, Alembic, psycopg 3, pydantic-settings; settings (`PRODUCT_NAME`, `DATABASE_URL`), database session, Alembic.
- Migration `0001`: table `companies` with the default company `My company` (`00000000-0000-0000-0000-000000000001`).
- A password with special characters (such as `@`) in `DATABASE_URL` is escaped automatically.
- Clear messages when PostgreSQL is not running, the password is wrong, the user or database is missing.
- Tests (11) run on a separate database `roofmetry_test_<random>` that is removed afterwards; leftovers from stopped runs are removed at the next run.
- Done when: upgrade on empty `roofmetry` ✔, clear error messages ✔ (tested), downgrade base + upgrade head ✔ (tested), separate test database ✔ (tested).

## Open

- Next module: DB-2 (projects and images).
