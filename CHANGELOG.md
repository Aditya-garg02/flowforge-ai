# Changelog

## v1.0.0-rc.1 · Unreleased

- Added the production Compose target with HTTPS ingress, a separate schema owner and PostgreSQL runtime role, explicit signup policy, and a documented backup and restore procedure.
- Added a persistent light theme across the console, canvas and analytics. The active workspace now survives reloads for the same account.
- Aligned worker management with workspace administration and deployment-level authorization. Worker admission changes create audit events.
- Hardened authenticated webhook handling, redaction of JSON keys, and membership rechecks when committing streamed uploads. Updated the patched Python cryptography dependency.
- Made readiness validate the deployed schema revision. Locked execution reads refresh a previously loaded PostgreSQL row before transitions. Invalid calendar boundaries now return a validation error.
- Preserved canvas node measurements when live execution state changes and kept lifecycle logs ordered when timestamps tie.
- Added release screenshots from the running application, an endpoint inventory, operational guidance, and release verification evidence.
- Refined the console and React Flow builder with a neutral graphite visual system, compact navigation density, restrained blue accents, semantic status colors, and responsive panel treatments. Recaptured the six release screenshots from the rebuilt web image.
- Hardened the parallel-monitor browser assertion to wait for the asynchronous persisted analytics aggregate instead of racing the execution stream.

## Implemented before the release candidate

- **Core** · Workspaces, sessions, immutable workflow versions, a typed custom DAG engine, a visual builder, and execution controls.
- **Distributed execution** · Redis and Celery, a durable PostgreSQL outbox, checkpoints, leases, retries, dead letters, and worker recovery.
- **Operations** · WebSockets, run timelines, analytics, cron schedules, mapped webhooks, and an administrator-only systems lab.
- **Platform** · AI Workflow Studio, Agent Studio, integrations, encrypted credentials, invitations, approvals, templates, scoped API keys, and SDKs.
- **Observability** · Prometheus metrics and alert rules, Jaeger traces, JSON logs, Locust, and reproducible 100-, 1,000-, and 10,000-task trials. Grafana was retired during release security review.

See [implementation status](docs/IMPLEMENTATION_STATUS.md) for phase-by-phase results.
