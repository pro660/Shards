-- Run as the local Compose database administrator. The caller sets direct_password over stdin.
BEGIN;
SET LOCAL log_statement = 'none';
SET LOCAL log_min_error_statement = 'panic';

SELECT 'CREATE ROLE shards_sql_console NOINHERIT'
WHERE NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'shards_sql_console')
\gexec

DO $guard$
BEGIN
    IF EXISTS (
        SELECT FROM pg_catalog.pg_roles AS r
        WHERE r.rolname = 'shards_sql_console' AND (
            r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls
            OR EXISTS (SELECT FROM pg_catalog.pg_auth_members AS m WHERE m.member = r.oid)
        )
    ) OR EXISTS (
        SELECT FROM pg_catalog.pg_namespace
        WHERE nspname <> 'sql_lab'
        AND pg_catalog.has_schema_privilege('shards_sql_console', oid, 'CREATE')
    )
      OR pg_catalog.has_database_privilege('shards_sql_console', current_database(), 'CREATE')
      OR EXISTS (
        SELECT FROM pg_catalog.pg_class AS c
        JOIN pg_catalog.pg_namespace AS s ON s.oid = c.relnamespace
        WHERE s.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
        AND (
            pg_catalog.has_table_privilege('shards_sql_console', c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,MAINTAIN')
            OR pg_catalog.has_any_column_privilege('shards_sql_console', c.oid, 'INSERT,UPDATE')
        )
    ) THEN
        RAISE EXCEPTION 'The SQL console role has unexpected privileges on the application database';
    END IF;
    IF EXISTS (
        SELECT FROM pg_catalog.pg_namespace
        WHERE nspname = 'sql_lab' AND nspowner <> 'shards_sql_console'::regrole
    ) THEN
        RAISE EXCEPTION 'The sql_lab schema already belongs to a different role';
    END IF;
END
$guard$;

ALTER ROLE shards_sql_console LOGIN NOINHERIT CONNECTION LIMIT 3 PASSWORD :'direct_password';
CREATE SCHEMA IF NOT EXISTS sql_lab AUTHORIZATION shards_sql_console;
GRANT USAGE ON SCHEMA public TO shards_sql_console;
\if :is_metadata
GRANT SELECT ON public.bucket_mapping, public.shards, public.migration_jobs TO shards_sql_console;
\else
GRANT SELECT ON public.orders TO shards_sql_console;
\endif
ALTER ROLE shards_sql_console SET search_path TO sql_lab, public;
ALTER ROLE shards_sql_console SET statement_timeout = '4s';
ALTER ROLE shards_sql_console SET lock_timeout = '2s';
ALTER ROLE shards_sql_console SET idle_in_transaction_session_timeout = '6s';
ALTER ROLE shards_sql_console SET temp_file_limit = '32MB';
COMMIT;
