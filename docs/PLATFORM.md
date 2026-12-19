# Integration Centre, workspaces, and developer platform

## Credential vault

Development startup adds a randomly generated local key to the ignored `.env` when neither vault setting exists. In a managed deployment, set `VAULT_KEYS` to a JSON map of key IDs to 32-byte keys encoded as exactly 64 hexadecimal characters. Set `VAULT_PRIMARY_KEY` to the ID used for new writes. Provision the settings to the API and workers and protect their environment. Back up the key ring separately from PostgreSQL.

The API encrypts each connection with AES-256-GCM, a random nonce, and authenticated context binding the workspace, credential ID, alias, connector kind, and revision. It returns an alias, revision, and test metadata. Choose the alias in a workflow node. The server resolves credentials during execution. The rotation form requires replacement values, and **Re-encrypt** moves an existing value to the current primary key. Keep the previous key until all active entries have been re-encrypted. Revocation clears the current encrypted payload and leaves a tombstone to block legacy-alias fallback. [AES-GCM reference](https://cryptography.io/en/latest/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM)

Workflow saves reject recognized secret formats and known vault secret values in node settings. Workflow exports, distributed task logs, and execution responses redact these values. AI input passes through redaction before submission. Detection is heuristic for arbitrary secrets users type in free text. Store credentials through the vault and pass aliases in definitions.

## Connector setup

The Integration Centre shows configured aliases, revisions, and the outcome of the last check. A successful passive test validates connectivity and the tested operation. It may require additional upstream permissions to run other operations. Test calls are bounded and do not send messages or request predictions. Where a connector has no passive verification API, its UI reports that configuration was checked.

The operator controls outbound reach before a credential can be saved or used. For HTTP connectors, add exact hostnames to `ENGINE_HTTP_HOSTS` and recreate the API and workers. Public HTTPS on port 443, checked DNS, TLS validation, bounded responses, and disabled redirects apply to vault-backed HTTP connectors. Database entries require an exact lower-case `host:port` entry in `INTEGRATION_DB_HOSTS`. Keep database credentials restricted to approved tables and use TLS when connecting to remote services.

| Integration | Implemented operation | Setup |
| --- | --- | --- |
| GitHub | Repository metadata and token identity check | Configure a fine-grained token restricted to selected repositories with Metadata read access. Allow `api.github.com`. [GitHub authenticated user](https://docs.github.com/en/rest/users/users#get-the-authenticated-user) |
| Gmail | Search message IDs and check the connected mailbox profile | Enable Gmail API, configure an OAuth web client, request `https://www.googleapis.com/auth/gmail.readonly` using offline access, and enter the client ID, client secret, and refresh token. Allow `oauth2.googleapis.com` and `gmail.googleapis.com`. [Google OAuth server flow](https://developers.google.com/identity/protocols/oauth2/web-server) |
| Google Sheets | Read values in a sheet range | Enable Sheets API, grant `https://www.googleapis.com/auth/spreadsheets.readonly` with offline access, and enter the client ID, secret, refresh token, and test spreadsheet ID. Give the OAuth user access to the spreadsheet. Allow `oauth2.googleapis.com` and `sheets.googleapis.com`. [Sheets values API](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/get) |
| Slack | Incoming webhook messages or bot messages | For incoming webhooks allow `hooks.slack.com`. The webhook check validates the configuration only. For bot messages install the app, grant `chat:write`, add it to the target channel, and allow `slack.com`. The bot check calls `auth.test`. [Slack auth.test](https://api.slack.com/methods/auth.test) |
| Discord | Incoming webhook messages and a read-only webhook check | Create the incoming webhook and allow `discord.com`. [Discord webhook resource](https://discord.com/developers/docs/resources/webhook#get-webhook-with-token) |
| PostgreSQL and MySQL | Structured parameterized SELECT and connection check | Add the host and port to `INTEGRATION_DB_HOSTS`, create a dedicated read-only account, and restrict the alias to permitted tables. |
| Generic REST | Authenticated GET, POST, PUT, PATCH, DELETE and optional GET test path | Set the base URL and optional bearer token. Node paths are relative to that base. Start mutations explicitly and use a Human Approval node where review is required. |
| OpenAI-compatible | Provider availability, model selection, and existing AI nodes | Set an allowlisted HTTPS `/v1` URL, bearer token, and supported models. Select the resulting alias in the studios. |
| Ollama | Provider availability, model selection, and existing AI nodes | Register an allowlisted HTTPS gateway with installed model names. For a local or private HTTP Ollama deployment, use the trusted operator settings in the [AI Studio guide](AI_STUDIO.md). |

For Google, obtain consent with your own OAuth client and a registered redirect URI by following Google's authorization-code flow. The Integration Centre accepts the resulting refresh token and obtains short-lived access tokens from Google's OAuth endpoint. It works with an OAuth grant created outside FlowForge.

### Portfolio adapters

The adapters follow local source contracts. Configure the HTTPS origin for an approved deployment. Connection checks and workflow operations remain separate. Verify the adapter with your actual deployment before using it in an automation.

| Project | Local source | Adapter contract |
| --- | --- | --- |
| PDF Studio | `backend/app/main.py` | `GET /api/health`. The extraction node sends a multipart `file` to `POST /api/extract-text` and maps `total`, `pages`, `text`, and `has_text`. FlowForge accepts a workspace PDF reference. |
| ModelForge AI | `backend/app/routes/models.py` | Authenticated `GET /api/inference/{deployment}/health`. Send `{"features":{...},"explain":false}` to the deployed `POST .../predict` endpoint with `X-API-Key`. Input fields come from your deployment schema. |
| CommerceIQ Global | `backend/app/main.py` and `backend/app/access.py` | `GET /api/datasets` tests authorized access. `GET /api/dashboard` reads the reporting overview, optionally filtered by dataset. The inspected source uses the `commerceiq_session` cookie. Supply a dedicated, expiring session value and rotate it on expiry. |

## Team workspaces and permissions

Each registered user gets a personal workspace. Create other workspaces from **Workspaces**. Team owners or admins can issue invitation codes bound to an email address and role for three days. Copy the code to the invitee through your authorized channel. The invitee signs in with the matching email and accepts the code from their Workspaces page. Existing memberships and invitation decisions are checked transactionally. FlowForge supplies a code for manual delivery.

| Role | Permissions |
| --- | --- |
| Owner | Manages all workspace resources and can manage admins. The owner membership is protected. |
| Admin | Manages connections, keys, and regular memberships, and can edit, operate, and approve workflows. |
| Editor | Edits and publishes workflows and controls executions. |
| Operator | Starts and controls published executions and decides human approvals. |
| Viewer | Reads workspace workflows and execution state. |

Use **Sign-in sessions** to revoke another session. Sign out to revoke the current session. Removing a member revokes API keys that they issued for the team. Workspace audit records membership administration, invitations, credential changes and tests, key changes, approval decisions, and workflow activity.

Add a **Human Approval** node directly before a sensitive branch. Once its dependencies finish, the scheduler persists an approval and waits for an owner, admin, or operator decision. Approving checkpoints the input and releases dependent nodes. Denial fails the gate. Independent branches can continue. Pausing controls scheduling separately, and retrying the gate creates a new decision. The approval applies to the pinned workflow version and task attempt.

## Marketplace

The gallery contains 12 curated templates covering sales reports, uptime checks, GitHub notifications, PDF extraction, summarization, feedback classification, CSV cleaning, database export, PDF reports, API synchronization, aggregation, and conditional alerts. The preview lists required connections, inputs, and deployment steps. Import creates an unpublished workflow in the selected workspace. Configure credentials and inputs, publish, then start or deploy the workflow.

## Developer Centre

Open **Developer Centre** for Swagger, the OpenAPI schema, API key management, and usage history. The local endpoints are `/api/docs` and `/api/openapi.json` on the console origin. Swagger uses the version-pinned UI assets bundled with the console. The JSON spec is served by FlowForge.

An owner or admin creates a time-limited key with explicit workflow, execution, or trigger read and write scopes. Copy the key at creation. Requests use `Authorization: Bearer ffk_...` and `X-FlowForge-Request: 1` on mutations. PostgreSQL stores the digest and display prefix. The key stays bound to one workspace and the issuer's current membership. Redis enforces a configurable per-key rate limit. API usage records the route pattern, method, response status, and duration. The browser session remains the mechanism for administrative operations and approval decisions.

Webhooks use a deployment bearer token by default. For GitHub, create a `github_signing` credential and choose its alias on a POST webhook deployment. Configure the same secret in GitHub with the JSON payload format. Verification uses the raw body and `X-Hub-Signature-256`. Accepted retries deduplicate across the associated `X-GitHub-Delivery` ID. Apply the existing workflow input mapping and 64 KiB body limit when choosing which GitHub events to subscribe to. [GitHub webhook signature validation](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries)

- Python SDK installation from the repository root uses `python -m pip install ./sdk/python`. The example in `sdk/python/examples/run.py` starts a published workflow with `FLOWFORGE_URL`, `FLOWFORGE_WORKSPACE`, `FLOWFORGE_API_KEY`, and `FLOWFORGE_WORKFLOW`.
- TypeScript SDK build from the repository root uses `frontend/node_modules/.bin/tsc -p sdk/typescript/tsconfig.json`. Run `node sdk/typescript/examples/list.mjs` with `FLOWFORGE_URL`, `FLOWFORGE_WORKSPACE`, and `FLOWFORGE_API_KEY`. It lists real workspace workflows.
