# Production configuration checklist

Complete this checklist on the deployment host before enabling public traffic. Use a secret manager or an operator-readable file outside Git. Never paste real values into issues, screenshots, CI logs, or workflow definitions.

## Required values

Generate independent values with a cryptographically secure generator, for example:

```sh
openssl rand -hex 32
```

| Setting | Purpose | Requirement |
| --- | --- | --- |
| `FLOWFORGE_DOMAIN` | Public HTTPS hostname | DNS must point to the Nginx host. |
| `FLOWFORGE_TLS_CERT_DIR` | TLS certificate mount | Supply the matching `fullchain.pem` and `privkey.pem` in a protected directory readable by UID 10001. Configure certificate issuance and renewal outside the application. |
| `ALLOWED_ORIGINS` | Exact browser origin allowlist | JSON array such as `["https://flowforge.example.com"]`; no wildcard or trailing slash. |
| `POSTGRES_BOOTSTRAP_PASSWORD` | Initial PostgreSQL superuser bootstrap | Used only on a fresh production volume. Store separately from the application password. |
| `POSTGRES_MIGRATOR_PASSWORD` | Alembic schema owner | Required by the migration service. |
| `POSTGRES_PASSWORD` | Restricted runtime database role | Used by API, workers, and scheduler. |
| `REDIS_PASSWORD` | Redis authentication | Required by API, workers, scheduler, and Redis health checks. |
| `VAULT_KEYS` | JSON key ring of 32-byte AES keys | Example shape: `{"key-2026":"<64 hex characters>"}`. Keep old keys during rotation. |
| `VAULT_PRIMARY_KEY` | Active key-ring entry | Must name an entry in `VAULT_KEYS`. |

The production API refuses to start when any required database, Redis, or vault secret is empty, contains a common placeholder marker, or has invalid vault key material. The startup validation does not expose secret values.

## Recommended controls

- Keep `REGISTRATION_ENABLED=false` after the initial private account bootstrap.
- Keep `FLOWFORGE_BIND_IP=127.0.0.1` until DNS, firewall, and reverse-proxy acceptance is complete.
- Use separate values for bootstrap, migrator, runtime, Redis, and vault secrets.
- Back up `VAULT_KEYS` separately from PostgreSQL. A database backup containing encrypted credentials cannot be recovered without the matching key ring.
- Rotate vault keys by adding the new 64-character hex key to `VAULT_KEYS`, setting `VAULT_PRIMARY_KEY` to it, restarting the API and workers, and verifying that existing credentials decrypt before removing the old key.
- Restrict `.env.production` to the deployment operator and keep it outside Git. Use `docker compose ... config --quiet` before startup, then inspect `docker compose ... ps` without printing the environment.
- Set `ENGINE_HTTP_HOSTS` and `INTEGRATION_DB_HOSTS` to explicit approved destinations. Keep public HTTPS egress and database connector allowlists narrow.

## Startup and acceptance

```sh
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml config --quiet
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml up --build --detach --wait --scale worker=2
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml ps
```

Confirm that only the web edge publishes host ports, `https://$FLOWFORGE_DOMAIN` serves the console, HTTP redirects to HTTPS, registration reports disabled, `/readyz` and `/metrics` are private, and the API, database, Redis, scheduler, and workers are healthy.

## Owner acceptance

- [ ] Domain and public TLS certificate accepted
- [ ] Secret manager or protected environment file configured
- [ ] Backup and restore drill completed with the vault key ring available
- [ ] Alert routing and log retention configured
- [ ] Workspace roles and external credentials reviewed
- [ ] Security contact and incident response owner recorded
