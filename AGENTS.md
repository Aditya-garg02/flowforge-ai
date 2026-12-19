# FlowForge AI engineering instructions

Read `docs/IMPLEMENTATION_STATUS.md`, `docs/ARCHITECTURE.md`, and `docs/ROADMAP.md` before changing behavior. Extend the active phase within the scope authorized for the current task. Phase transitions require explicit direction.

- Preserve the frontend, API, service, repository, and storage boundaries. Browsers call FastAPI through the same-origin proxy. PostgreSQL owns durable workflow, execution, identity, and audit state. Redis holds transient coordination state.
- Require membership for every workspace resource and an appropriate role for mutations. Apply workspace scope in repository queries and cover isolation with tests when adding routes. Keep foreign-key and cross-workspace constraints when changing schemas.
- Manage schema changes with reviewed Alembic revisions. Exercise upgrades against PostgreSQL and preserve data from earlier versions. Keep workflow mutations and their audit events transactional.
- Use environment-based secrets. Keep credentials, cookies, and raw tokens out of source, logs, and fixtures. Retain the cookie and CSRF controls for browser requests. Design integrations with scoped credentials and explicit trust boundaries.
- Keep orchestration deterministic. Treat AI suggestions as data that must pass validation. Keep user-supplied code outside the API process and review isolation before introducing custom code nodes.
- Keep dispatch intents, leases, and outcomes transactional and authoritative in PostgreSQL. Preserve attempt fencing for every worker write. Review externally visible effects before allowing retries or section replay.
- Connect UI actions and metrics to working backend functionality. Label examples as examples. Preserve accessible labels, focus, keyboard behavior, and responsive layouts.
- Maintain dependency locks and update documentation when behavior changes. Run the pytest suite, PostgreSQL and Redis integration suite, frontend type check, both linters, production build, and Playwright for relevant changes. Document any checks that could not run.
- Keep Git operations local unless the user explicitly authorizes a push. Avoid logging generated credentials while validating Compose.
