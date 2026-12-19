#!/bin/sh
set -eu

psql --no-psqlrc --set=ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv database POSTGRES_DB
\getenv migrator_password FLOWFORGE_MIGRATOR_PASSWORD
\getenv runtime_password FLOWFORGE_RUNTIME_PASSWORD
CREATE ROLE flowforge_migrator LOGIN PASSWORD :'migrator_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE flowforge_runtime LOGIN PASSWORD :'runtime_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
ALTER DATABASE :"database" OWNER TO flowforge_migrator;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO flowforge_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE flowforge_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO flowforge_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE flowforge_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO flowforge_runtime;
SQL
