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

## Open

- Next module: DB-4 (confirmed measurements that cannot be changed).
- `save_outline` does not touch `projects.updated_at`; decide in API-6 whether saving should move a project to the top of the list.
