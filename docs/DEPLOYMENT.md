# Deployment and recovery

The production Compose overlay is a single-host candidate. The release verification uses a loopback-only stack and a local certificate authority. Public DNS, public certificate issuance, replication, and failover require separate acceptance checks in the target environment.

## Development

Install Docker Engine with the Compose plugin, or Docker Desktop with Linux containers. On Windows, run from the repository root.

```powershell
& .\infra\Initialize-DevEnvironment.ps1
docker compose up --build --detach --wait --scale worker=2
```

The default console is [127.0.0.1:3000](http://127.0.0.1:3000). The development API is on port 8000. Both bind only to loopback. Nginx serves the frontend and `/readyz`. The scheduler and workers use private PostgreSQL and Redis. `docker compose down` stops the services and preserves the database volume.

## Cloud-hosted demo

The public demo is available at [flowforge-ai-demo-icmd.onrender.com](https://flowforge-ai-demo-icmd.onrender.com). The initial Render free PostgreSQL database was migrated on 2026-12-20 to a dedicated free Neon PostgreSQL 17 project in Singapore. The existing Render free web service and public URL were preserved. The migration verified matching signatures for 27 tables and 142 rows, including all account, workflow and execution records. A private Neon snapshot was created after the transfer. A synthetic account created before the migration retained its workflow and historical run and successfully started a new nine-task workflow on Neon. The service was then redeployed with the source database connection cleared. The restricted runtime role's TLS connection was verified at startup, and the original-account and fresh-account workflow checks passed again. The hosted Chromium visual-builder and webhook/interval-schedule tests passed in 38.7 and 30.7 seconds respectively. No model credentials or paid compute resources were configured.

A cloud installation runs independently of the developer's computer. The Render free-tier demo uses [`render.yaml`](../render.yaml) and [`Dockerfile.render`](../Dockerfile.render). One web service serves the built console and API using a same-origin Nginx proxy. The container runs the PostgreSQL-backed scheduler, one Celery worker, and a password-protected loopback Redis broker. The separate Neon database stores authoritative state and uses a direct TLS connection with hostname and certificate verification. Set `FLOWFORGE_NEON_DATABASE_URL` as a secret in Render, using a direct Neon connection. Render generates the runtime database password, broker password, and vault seed. Startup migrates the schema with the database owner, grants data access to a distinct runtime role, and removes the owner credentials from application processes. The hosted scheduler uses a two-second polling interval to reduce external database traffic. The existing Blueprint has automatic syncing disabled, and new deployments use the updated Neon-only profile.

For a fresh hosted instance, create a free Neon PostgreSQL 17 database, configure its direct owner URL securely in Render, and deploy the web service. The one-time migration implementation is in [`infra/render/migrate_database.py`](../infra/render/migrate_database.py). The migration from the old private database used a maintenance window, an owner-only write fence, a temporary `pg_dump` archive and transactional restoration. Source and destination table counts and content signatures, plus sequence state, were compared before recording the checkpoint. The original database remains available for recovery until its own expiration. Recovery must account for new writes made on Neon after cutover.

This profile is intended for portfolio demonstrations with bounded request concurrency, one worker slot, restricted uploads, no configured external integration destinations, and the systems lab disabled. AI requires a separately configured provider. Render sleeps after inactivity, so scheduled and background work can pause until the next wake. Neon Free has no fixed 30-day database expiration but applies monthly compute and network quotas and a storage cap. The local Redis broker remains ephemeral. Durable dispatch intents remain in Neon PostgreSQL. This profile has no availability or performance guarantee. Use the full Compose configuration for independently scalable workers and optional private telemetry. [Render free-tier details](https://render.com/docs/free) · [Neon free-tier details](https://neon.com/docs/introduction/plans) · [Release audit](RELEASE_AUDIT.md)

## Single-host HTTPS configuration

1. Copy [.env.production.example](../.env.production.example) to `.env.production` and make the file readable only by the deployment operator. Set the public hostname and exact `ALLOWED_ORIGINS` JSON array. Set `FLOWFORGE_TLS_CERT_DIR` to a protected host directory containing `fullchain.pem` and `privkey.pem` for the hostname. Provision separate random secrets for the bootstrap administrator, schema owner, runtime role, and Redis. Configure a backed-up `VAULT_KEYS` key ring and `VAULT_PRIMARY_KEY` before storing connections.
2. Leave the listeners on loopback for a local test. For an approved public deployment, configure DNS and the firewall so traffic on ports 80 and 443 reaches Nginx. Point `FLOWFORGE_BIND_IP` at the intended ingress interface. Keep the database, Redis, telemetry, and direct API ports unpublished. A separate monitoring overlay is intended for private operator access.
3. Keep signup closed after provisioning accounts. Temporarily set `REGISTRATION_ENABLED=true` during a private bootstrap window to create the initial accounts, then return it to `false` and recreate the API. Invitations grant workspace membership to registered users. They do not create an account or verify the mailbox.

```sh
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml config --quiet
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml up --build --detach --wait --scale worker=2
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml ps
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml exec -T api alembic current
```

Only the web service publishes host ports. Nginx terminates TLS 1.2 or 1.3, serves the built frontend and proxies same-origin API and WebSocket traffic. It redirects HTTP to the configured HTTPS hostname and port. The application trusts forwarded IP information only from Nginx’s configured address on the ingress bridge. If the default subnet overlaps local infrastructure, change `FLOWFORGE_INGRESS_SUBNET`, `FLOWFORGE_INGRESS_DYNAMIC_RANGE`, and `FLOWFORGE_PROXY_IP` together. Keep the proxy address outside the dynamic pool. Other services remain on the application network. [Compose merge rules](https://docs.docker.com/reference/compose-file/merge/) · [Nginx HTTPS configuration](https://nginx.org/en/docs/http/configuring_https_servers.html) · [WebSocket proxying](https://nginx.org/en/docs/http/websocket.html)

The production database initializer runs only on a fresh PostgreSQL volume. `postgres` bootstraps the cluster, `flowforge_migrator` owns the application schema, and `flowforge_runtime` gets constrained data access without DDL or superuser rights. Move an existing development database into a new production database using a tested backup and restore. Local Redis intentionally keeps transient broker and throttle data in memory.

### Certificate issuance and renewal

Obtain the certificate from an approved ACME client or your organization's certificate authority. The edge runs as UID 10001 and mounts the certificate directory read-only. On Linux, restrict the directory to authorized operators and give UID 10001 read access to the key (for example, owner 10001 and mode 0400). Copy the issued chain and key into the mounted directory; symlinks must resolve within that mount. Keep the private key outside Git. Automate renewal with your chosen certificate manager and run a configuration test before reloading the edge:

```sh
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml exec -T web nginx -e /dev/stderr -c /etc/nginx/flowforge-nginx.conf -t
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml exec -T web nginx -e /dev/stderr -c /etc/nginx/flowforge-nginx.conf -s reload
```

Monitor certificate expiration and verify the renewed chain from a client. For an isolated Windows loopback test, `infra/Initialize-ProductionVerification.ps1` generates an ephemeral CA and localhost certificate in the ignored runtime directory. [Production checklist](PRODUCTION_CHECKLIST.md)

## Health and upgrades

The API liveness check is `/healthz`. `/readyz` requires PostgreSQL at the candidate’s exact Alembic head and a Redis ping. The production edge runs readiness over its container-local listener. Public requests to these health endpoints or `/metrics` return 404. Worker and scheduler health use fresh process heartbeats in a private container directory. An authorized deployer can inspect the stock Docker health state.

Before an upgrade, take an encrypted backup and hold new runs and deliveries during the migration window. The `migrate` service must exit successfully before a new API or worker image starts. Confirm `alembic current`, readiness, an authenticated operation, and a harmless workflow execution before reopening traffic. Review long-running migrations and trigger changes on a restored staging copy. For rollback across an incompatible database change, restore the corresponding snapshot and deploy the matching code version in a fresh project.

## PostgreSQL backup

The commands below build the archive inside the container and copy it byte-for-byte. This works from PowerShell as well as Unix shells. Create a protected local `backups` directory first.

```sh
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml exec -T db sh -ec 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/flowforge.dump'
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml cp db:/tmp/flowforge.dump backups/flowforge.dump
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml exec -T db sh -ec 'pg_restore --list /tmp/flowforge.dump >/dev/null && rm /tmp/flowforge.dump'
```

The archive includes users, data, execution outputs, uploads, and encrypted credential envelopes. Encrypt it at rest and in transit. Store the vault key ring separately in the secret manager and test that a restored vault entry remains decryptable. Redis needs no durable backup for the default scheduler design. If losing Redis, unclaimed attempts can be redriven from PostgreSQL. [PostgreSQL backup and restore](https://www.postgresql.org/docs/17/backup.html)

The repository also includes `infra/postgres/backup.ps1` and `infra/postgres/restore.ps1` for repeatable Windows operator runs. They copy the custom-format archive through the database container so PowerShell does not reinterpret binary output.

## Restore drill

Use a fresh project and an empty database initialized by the production overlay. Start only `db` and `redis` first. Keep the restored stack private with scheduler and worker services stopped until an operator reviews open runs, trigger schedules, and external effect risk. Keep the deployment egress policy closed during validation.

```sh
docker compose -p flowforge-restore --env-file .env.production -f compose.yaml -f compose.production.yaml up --detach --wait db redis
docker compose -p flowforge-restore --env-file .env.production -f compose.yaml -f compose.production.yaml cp backups/flowforge.dump db:/tmp/flowforge.dump
docker compose -p flowforge-restore --env-file .env.production -f compose.yaml -f compose.production.yaml exec -T db sh -ec 'pg_restore --exit-on-error --single-transaction --no-owner --no-privileges --role=flowforge_migrator -U "$POSTGRES_USER" -d "$POSTGRES_DB" /tmp/flowforge.dump'
docker compose -p flowforge-restore --env-file .env.production -f compose.yaml -f compose.production.yaml run --rm migrate
```

An isolated project needs a distinct ingress subnet if the source production project is on the same Docker daemon. After validation, remove the temporary container copy of the archive and follow the retention policy for the retained encrypted copy. Select a new project or verified named volume for any subsequent restore. [Restore options](https://www.postgresql.org/docs/17/app-pgrestore.html)

## Rollback

Tag each approved API and frontend image before deployment. To roll back application code, stop new dispatches, drain workers, deploy the previously approved image digests, and verify `/readyz`, worker heartbeats, and a harmless workflow run. A migration downgrade is only supported where its revision implements a reversible downgrade. For an incompatible schema change, restore the matching PostgreSQL snapshot into a fresh project and deploy the matching image; do not downgrade a live production database by guesswork. In-flight runs remain durable in PostgreSQL and are reconciled by the scheduler, but external side effects that already reached a provider cannot be rolled back by FlowForge.
