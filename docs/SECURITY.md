# Security

## Phase 1 controls

- Passwords use Argon2id with 64 MiB of memory, three iterations, and parallelism of two. Registration requires 12–128 characters. Login uses a dummy verification for unknown accounts and returns the same result for unknown accounts and incorrect passwords. [OWASP Password Storage Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
- Sessions use a 256-bit random token in a host-only, HttpOnly, SameSite=Lax cookie. Production settings default to `Secure` and use the `__Host-` prefix. PostgreSQL stores only the SHA-256 token digest and expiry. Sign-in rotates the browser's previous session and sign-out revokes it. [OWASP Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)
- Mutations require the `X-FlowForge-Request: 1` header. When present, the `Origin` header must match an explicitly configured origin. The starter serves the API through a same-origin proxy. [OWASP CSRF Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)
- Registration and login share a fixed-window Redis throttle per observed client address and return `Retry-After` when limited. The API returns HTTP 503 for these operations if Redis cannot enforce the limit.
- Workspace authorization checks membership and role before access. Draft reads and writes include a workspace predicate. Audit records commit with workflow mutations. Error payloads omit passwords, tokens, connection strings, and submitted field values.
- Compose publishes the console and API on loopback only and keeps PostgreSQL and Redis ports internal. Generated secrets live in the ignored `.env`. The local HTTP profile sets `SESSION_COOKIE_SECURE=false` for development.

## Deployment boundary

The supplied Compose stack is a development environment. A public deployment requires HTTPS, `SESSION_COOKIE_SECURE=true`, and `ALLOWED_ORIGINS` set to the exact trusted HTTPS origin. Configure an ingress body limit, trusted proxy addresses, and additional abuse protection. Behind the default Compose proxy the API can observe a shared proxy address for authentication throttling. Use ingress limits and a verified proxy trust configuration for per-client enforcement.

Public account verification, account recovery, MFA, secret management, database backup and restore automation, durable monitoring, and scheduled global session pruning remain roadmap items. Expired sessions are rejected and pruned for a user during successful sign-in.

## Workflow execution

- The worker executes registered Python nodes with typed configuration. Workflow data can select JSON values and use predefined operations. It cannot supply executable code or command strings.
- The HTTP node accepts exact operator-allowlisted public DNS hostnames over HTTPS on port 443. The connector uses the checked DNS addresses and verifies TLS for the original hostname. It rejects private, link-local, multicast, and special-use destinations, including DNS answers that mix allowed and blocked addresses. Redirects, environment proxies, ambient cookies, and response decompression are disabled. The response is capped at 64 KiB. Use a network egress policy for exposed deployments. [OWASP SSRF Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html)
- Execution inputs, outputs, version definitions, and configured log messages are persisted and visible to authorized workspace members. Keep credentials and sensitive payloads out of these fields. A timeout or cancellation cannot roll back an external effect. Exactly-once external side effects cannot be guaranteed without cooperation from the external service. Phase 3 refuses automatic or manual replay of an HTTP POST after that task has begun.
- Redis is a private transport accepting JSON task messages. Messages contain a dispatch key, while typed node configuration and inputs are read from PostgreSQL. Worker assignment and lease checks fence result and log writes. Deployment operator UUIDs are explicitly configured before those users can change worker admission.

## Phase 4 connector controls

- Credential references resolve against worker-only configuration keyed by workspace UUID and alias. Database hosts and table allowlists come from operator configuration. Use dedicated accounts with read-only grants and trusted TLS endpoints. Database and messaging credentials are deployment secrets. Keep the environment file private.
- SQLite reads an uploaded database snapshot in memory with read-only mode, a table-scoped statement authorizer, and a progress deadline. Network queries use structured selection, driver-bound values, read-only sessions, and bounded rows. There is no arbitrary SQL field in workflow JSON.
- File uploads use a bounded stream with allowed extensions, generated storage IDs, scoped access, and attachment downloads. Readers bound rows, columns, archive expansion, or extracted text. Worker file generation commits with the successful fenced attempt. [OWASP File Upload Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html)
- Slack and Discord credentials must use supported provider hostnames and incoming webhook paths. Their traffic uses the existing HTTPS allowlist and pinned resolver. SMTP uses pinned public DNS, certificate validation, implicit TLS, and a configured recipient allowlist. HTTP mutation and messaging nodes block replay after an attempt begins.
- Webhook trigger bearer tokens are hashed in PostgreSQL. Redis fails closed when it cannot enforce the per-trigger throttle. The trigger must be enabled on a published version. The node test endpoint uses only registered local nodes and a short timeout.

## Monitoring and AI

- Execution streams require the existing session cookie, an exact trusted browser origin, and membership in the requested workspace. Authorization is reevaluated during streaming. The API limits concurrent streams per process, bounds the snapshot’s log and delivery history, and uses the same workspace lookup as REST.
- Webhook mappings can read only the bounded JSON body and query strings, never headers or authentication material. The published input contract is validated before enqueue. Request bodies and bearer values are not added to the delivery history.
- AI provider endpoints and credential aliases are trusted operator configuration. Browser and workflow inputs cannot select arbitrary hostnames. Connections enforce deadlines, bounded responses, no redirects, and no ambient proxies or cookies. Use HTTPS for remote providers and a private network for local models.
- AI instruction and tool channels are separate. Documents and tool results are untrusted data. The server checks tool names, arguments, workspace scope, budgets, and approval state independently of the provider response. AI calls cannot change workflow versions or dispatch runs. Review output before saving or applying it.
- Diagnostic redaction covers common password, bearer-token, credential-field, API-key and URL credential formats. It is heuristic. Use sensitive-data handling policies for logs, provider configuration, and AI prompts. Agent request history persists the requested task and clears working context after a terminal decision.

## Phase 7 access and credentials

- Team membership is checked per request. Owner membership is protected, and only owners manage admin roles. Invitation codes are stored as digests, expire, and can only be redeemed by the signed-in account with the matching email. The invitation flow uses manual code delivery.
- Vault writes use AES-256-GCM with random nonces and workspace-specific authenticated context. Keep keys outside the database and retain previous keys until active values are re-encrypted. The browser can submit credentials at creation and replacement. Validating, reading, or testing credentials returns status metadata.
- API key digests and revocation live in PostgreSQL. Keys are limited by a route-and-method scope allowlist, their issuing workspace, and the issuer's current membership. Redis rate limits fail closed. Usage and audit rows omit raw keys, headers, query strings, and bodies.
- GitHub signature deployments verify HMAC-SHA256 over raw request bytes and deduplicate by delivery ID after verification. Standard deployments continue to require a bearer token. Workflow approval decisions require a browser session and an authorized role, and they are tied to the current attempt.
## Observability and testing environments

Expose Prometheus scrapes and Jaeger queries on a private operational network. The main frontend proxy blocks direct metrics access. API and worker traces record identifiers and execution metadata without carrying credentials, external payloads, or workflow values. Operations teams with trace access can correlate records across projects.

The lab requires an explicitly designated separate PostgreSQL database, a lab grant, and workspace administrative privileges. It accepts fixed synthetic scenarios with resource limits, deadlines, and high-load confirmation. Worker termination and scheduler restart use a local host tool that verifies the Compose project and container labels. The application never receives the host Docker socket. [Lab setup and limits](OBSERVABILITY.md)

## Release deployment boundaries

The HTTPS edge accepts trusted proxy headers only from its configured private address. The database, Redis, direct API, telemetry and worker containers have no public host bindings in the production overlay. The runtime database role has constrained data access and Alembic uses a separate schema owner. Signup can be disabled after a private bootstrap window. The API requires a deployment operator and an owner or admin role in the selected workspace for worker drain and resume. The change commits with an audit event. [Deployment and recovery](DEPLOYMENT.md) · [Local security findings](RELEASE_AUDIT.md)

Production configuration rejects insecure session-cookie transport, empty or HTTP browser origins, an enabled testing lab, short database and broker passwords, and reused database and broker credentials. Swagger UI assets are version-pinned to the same console origin, with external schema validation disabled.
