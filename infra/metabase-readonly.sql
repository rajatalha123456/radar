-- AN-04: read-only database user for the optional Metabase container.
-- Run with `make metabase-user` (it passes METABASE_DB_PASSWORD from .env as :ro_password).
-- Safe to run again after every migration: it re-grants SELECT on new tables.
--
-- Metabase sees business data only. Kept out: users (password hashes, TOTP secrets),
-- settings, mailboxes, audit_logs, notifications, ai_results / ai_usage (prompts and AI
-- output), meetings (call transcripts) and proposal_versions (proposal text). A view
-- `metabase_users` gives names and roles for joins on owner_id.
\set ON_ERROR_STOP on

SELECT format('CREATE ROLE metabase_ro LOGIN PASSWORD %L', :'ro_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'metabase_ro') \gexec
SELECT format('ALTER ROLE metabase_ro LOGIN PASSWORD %L', :'ro_password') \gexec

ALTER ROLE metabase_ro SET default_transaction_read_only = on;
ALTER ROLE metabase_ro SET statement_timeout = '60s';
ALTER ROLE metabase_ro CONNECTION LIMIT 5;

SELECT format('GRANT CONNECT ON DATABASE %I TO metabase_ro', current_database()) \gexec
GRANT USAGE ON SCHEMA public TO metabase_ro;
REVOKE CREATE ON SCHEMA public FROM metabase_ro;

-- Start from nothing, then grant table by table (tables added later stay hidden until
-- this script runs again).
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM metabase_ro;
SELECT format('GRANT SELECT ON %I TO metabase_ro', tablename)
FROM pg_tables
WHERE schemaname = 'public'
  AND tablename NOT IN (
    'users', 'settings', 'mailboxes', 'audit_logs', 'notifications',
    'ai_results', 'ai_usage', 'meetings', 'proposal_versions', 'alembic_version'
  )
ORDER BY tablename \gexec

CREATE OR REPLACE VIEW metabase_users AS
  SELECT id, name, roles, is_active FROM users;
GRANT SELECT ON metabase_users TO metabase_ro;
