# Contributing to FlowForge AI

Use the development Compose project and synthetic data for changes involving credentials, workflows, or distributed failures. Read [AGENTS.md](AGENTS.md), the [system design](docs/SYSTEM_DESIGN.md), and the [development guide](docs/DEVELOPMENT.md) before changing behavior.

1. Create a local branch for one coherent change. Include the affected workflow, workspace role, and expected behavior in the issue or review description.
2. Keep migrations additive when possible. Test upgrades against PostgreSQL and preserve transactional audit events, immutable versions, idempotency, and worker lease fencing.
3. Extend the existing registry for new nodes. Define schemas, outbound resource and replay policy, and a deterministic fixture that exercises both success and failure.
4. Update documentation and verify backend, browser, and worker behavior. Run secret checks before staging. Review both themes and keyboard access for changes to the console.

Use [Development checks](docs/DEVELOPMENT.md) for the full command sequence and [Release checks](docs/RELEASE_AUDIT.md) for publication safety. Report suspected security issues privately using [SECURITY.md](SECURITY.md).

Licensing is pending the repository owner's approval. Confirm contribution and redistribution terms before sending contributions to a published repository.
