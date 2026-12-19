# Security policy

Report suspected vulnerabilities privately to the repository owner. Use GitHub Private Vulnerability Reporting once it is enabled for the repository. Before that channel is available, contact the owner directly. Keep credentials, private workspace data, and exploit material out of public issues. Provide the affected version, component, impact, and a sanitized description of the behavior.

Until publication, the private contact is a placeholder owner action: replace `SECURITY_CONTACT@example.com` with the owner's monitored security mailbox before creating a public repository. Do not send sensitive reports to the placeholder.

The current verification applies to the unreleased v1.0 candidate. Review the [threat model](docs/SECURITY.md) and [deployment boundaries](docs/DEPLOYMENT.md) before enabling any external access.

Supported versions: only the current unreleased `v1.0.0-rc.1` candidate receives fixes before the first public release. Older local snapshots are unsupported.

FlowForge uses Argon2id passwords, expiring PostgreSQL-backed sessions, exact-origin checks on browser mutations and WebSockets, scoped integration and key permissions, and AES-GCM for vault credentials. Workspaces share deployment infrastructure, so deployment operators have separate permissions for worker control. The development lab requires a distinct stack and an explicit host-issued grant.

FlowForge supports private, credentialed services through approved connectors. External systems remain responsible for honoring idempotency keys or duplicate-detection contracts for actions they receive. Multi-host deployment, incident response, provider trust, backups, TLS ingress, credential rotation, and host patching are operator responsibilities. [Detailed security model](docs/SECURITY.md)
