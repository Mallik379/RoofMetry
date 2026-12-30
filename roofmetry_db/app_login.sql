-- The second database login, for the app itself (DB-14).
--
-- Run this ONCE per PostgreSQL server, as the user `postgres`, for example in pgAdmin:
-- right-click a database, "Query Tool", paste, put in your own password, run.
-- Never save the password in this file. API-38 will need it in `.env`.
--
-- The login owns nothing and cannot switch the protection between companies off. Its rights
-- on the tables are given by migration 0015, separately in every database.

CREATE ROLE roof_app LOGIN PASSWORD 'put-your-own-password-here'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;

-- The owner of the tables may act as the app, never the other way round. The tests use it.
GRANT roof_app TO roof;
