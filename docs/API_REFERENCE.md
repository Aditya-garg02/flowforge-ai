# REST API reference

The console serves Swagger at `/api/docs` and OpenAPI JSON at `/api/openapi.json`. The release OpenAPI document exposes 97 operations across 74 HTTP paths. Use the live contract for request and response schemas. The redundant FastAPI documentation routes are disabled. Swagger uses the pinned, same-origin assets included in the console build.

## Authentication and authorization

- Browser requests use an HttpOnly session cookie. Endpoints marked with the mutation guard require `X-FlowForge-Request: 1`. Browser requests with an `Origin` must match an exact configured trusted origin. Scope every workspace request to a membership and use the role required by its operation.
- Scoped API keys are opt-in per route family. Send `Authorization: Bearer <workspace-key>` and the mutation marker where required. The scopes are `workflows:read`, `workflows:write`, `executions:read`, `executions:write`, `triggers:read`, and `triggers:write`. Key grants intersect the issuer’s current workspace role. Platform administration, credential management, approvals, provider tooling, lab controls, and execution streams require a browser session.
- A public webhook authenticates with its deployment bearer value or the configured GitHub signature. Signed GitHub deliveries require a valid `X-GitHub-Delivery` UUID along with `X-Hub-Signature-256`. Generic webhooks accept an optional `Idempotency-Key` scoped to the deployment. That value is distinct from a workspace API key.
- A start request’s optional `Idempotency-Key` binds the workspace, workflow, and submitted request. Reusing it with different inputs or version selection returns `409`. Draft writes use an optimistic `revision`.

Use the `request_id` in the JSON error and `X-Request-ID` response header to correlate a failure in deployment logs. Typical responses include `401` for authentication, `403` for denied permissions or request guards, `404` for an unavailable resource, `409` for a revision or state conflict, `422` for invalid input, and `429` when throttled. A `503` can indicate an unavailable service dependency. Pagination varies by endpoint, and the OpenAPI specification describes each route’s bounds.

`GET /api/v1/workspaces/{workspace_id}/executions/{run_id}/monitor` returns the baseline snapshot. Connect to `/api/v1/workspaces/{workspace_id}/executions/{run_id}/stream` over a same-origin WebSocket using the session cookie and trusted `Origin`. The socket is outside OpenAPI. Recheck the REST snapshot after reconnecting. [Webhooks and monitoring](OPERATIONS.md) · [PowerShell example](../examples/README.md) · [API key setup and SDK examples](PLATFORM.md#developer-centre)

## Route inventory

<!-- generated-route-inventory -->

### AI Studio

| Method | Route | Operation |
| --- | --- | --- |
| GET / POST | `/api/v1/workspaces/{workspace_id}/agents` | List Agents / Create Agent |
| POST | `/api/v1/workspaces/{workspace_id}/agents/{agent_id}/runs` | Start Agent |
| GET / POST | `/api/v1/workspaces/{workspace_id}/agents/{agent_id}/versions` | List Versions / Update Agent |
| POST | `/api/v1/workspaces/{workspace_id}/ai/generate` | Generate |
| GET | `/api/v1/workspaces/{workspace_id}/ai/history` | History |
| POST | `/api/v1/workspaces/{workspace_id}/ai/history/{record_id}/approval` | Approve |
| POST | `/api/v1/workspaces/{workspace_id}/ai/history/{record_id}/draft` | Save |
| GET | `/api/v1/workspaces/{workspace_id}/ai/providers` | Providers |
| POST | `/api/v1/workspaces/{workspace_id}/ai/providers/health` | Health |
| GET | `/api/v1/workspaces/{workspace_id}/ai/usage` | Usage |
| POST | `/api/v1/workspaces/{workspace_id}/executions/{run_id}/analyze` | Analyze |
| GET / POST | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/optimize` | Optimize / Explain |

### Analytics

| Method | Route | Operation |
| --- | --- | --- |
| GET | `/api/v1/workspaces/{workspace_id}/analytics` | Analytics |

### Authentication

| Method | Route | Operation |
| --- | --- | --- |
| POST | `/api/v1/auth/login` | Login |
| POST | `/api/v1/auth/logout` | Logout |
| GET | `/api/v1/auth/me` | Me |
| POST | `/api/v1/auth/register` | Register |
| GET | `/api/v1/auth/registration` | Registration |

### Builder

| Method | Route | Operation |
| --- | --- | --- |
| GET / PATCH | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/draft` | Get Draft / Save Draft |
| POST | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/duplicate` | Duplicate |
| POST | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/export` | Export Draft |
| POST | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/test-node` | Test Node |
| POST | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/validate` | Validate Graph |

### Distributed systems lab

| Method | Route | Operation |
| --- | --- | --- |
| GET / POST | `/api/v1/workspaces/{workspace_id}/lab` | Experiments / Create |
| GET | `/api/v1/workspaces/{workspace_id}/lab/{experiment_id}` | Detail |
| POST | `/api/v1/workspaces/{workspace_id}/lab/{experiment_id}/cancel` | Cancel |
| GET | `/api/v1/workspaces/{workspace_id}/lab/{experiment_id}/report` | Measurements |

### Execution

| Method | Route | Operation |
| --- | --- | --- |
| GET | `/api/v1/node-types` | Node Types |
| GET | `/api/v1/workspaces/{workspace_id}/executions` | Workspace History |
| GET | `/api/v1/workspaces/{workspace_id}/executions/{run_id}` | Inspect Run |
| POST | `/api/v1/workspaces/{workspace_id}/executions/{run_id}/cancel` | Cancellation |
| POST | `/api/v1/workspaces/{workspace_id}/executions/{run_id}/pause` | Pause Run |
| POST | `/api/v1/workspaces/{workspace_id}/executions/{run_id}/resume` | Resume Run |
| POST | `/api/v1/workspaces/{workspace_id}/executions/{run_id}/retry` | Retry Run |
| GET | `/api/v1/workspaces/{workspace_id}/executions/{run_id}/tasks/{node_id}` | Inspect Task |
| POST | `/api/v1/workspaces/{workspace_id}/executions/{run_id}/tasks/{node_id}/retry` | Retry Task |
| GET / POST | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/executions` | History / Start |
| GET / POST | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/versions` | List Versions / Publish Version |
| GET | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/versions/{number}` | Get Version |

### Health

| Method | Route | Operation |
| --- | --- | --- |
| GET | `/healthz` | Live |
| GET | `/readyz` | Ready |

### Integration Centre

| Method | Route | Operation |
| --- | --- | --- |
| GET / POST | `/api/v1/workspaces/{workspace_id}/connections` | List Connections / Create |
| PATCH / DELETE | `/api/v1/workspaces/{workspace_id}/connections/{alias}` | Rotate / Revoke |
| POST | `/api/v1/workspaces/{workspace_id}/connections/{alias}/test` | Test |

### Monitoring

| Method | Route | Operation |
| --- | --- | --- |
| GET | `/api/v1/workspaces/{workspace_id}/executions/{run_id}/monitor` | Resync |

### Operations

| Method | Route | Operation |
| --- | --- | --- |
| GET | `/api/v1/workspaces/{workspace_id}/queues` | Queues |
| GET | `/api/v1/workspaces/{workspace_id}/workers` | Workers |
| PATCH | `/api/v1/workspaces/{workspace_id}/workers/{worker_id}` | Change Worker |

### Templates

| Method | Route | Operation |
| --- | --- | --- |
| GET | `/api/v1/workspaces/{workspace_id}/templates` | Catalog |
| POST | `/api/v1/workspaces/{workspace_id}/templates/{slug}/import` | Import Template |

### Triggers

| Method | Route | Operation |
| --- | --- | --- |
| GET / POST / PUT / PATCH / DELETE | `/api/v1/webhooks/{trigger_id}` | Receive |
| GET / POST | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/triggers` | List Triggers / Deploy |
| POST | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/triggers/preview` | Preview Schedule |
| PATCH / DELETE | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/triggers/{trigger_id}` | Toggle / Disable |
| GET | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}/triggers/{trigger_id}/history` | History |

### Workflow approvals

| Method | Route | Operation |
| --- | --- | --- |
| GET | `/api/v1/workspaces/{workspace_id}/executions/{run_id}/approvals` | Approvals |
| POST | `/api/v1/workspaces/{workspace_id}/executions/{run_id}/approvals/{approval_id}` | Decide |

### Workspace administration

| Method | Route | Operation |
| --- | --- | --- |
| GET | `/api/v1/auth/sessions` | Sessions |
| DELETE | `/api/v1/auth/sessions/{target}` | Revoke Session |
| POST | `/api/v1/invitations/accept` | Accept |
| POST | `/api/v1/workspaces` | Create Team |
| GET / POST | `/api/v1/workspaces/{workspace_id}/api-keys` | Keys / Create Key |
| DELETE | `/api/v1/workspaces/{workspace_id}/api-keys/{key_id}` | Revoke Key |
| GET | `/api/v1/workspaces/{workspace_id}/api-usage` | Usage |
| GET | `/api/v1/workspaces/{workspace_id}/audit` | Audits |
| GET / POST | `/api/v1/workspaces/{workspace_id}/invitations` | Invitations / Invite |
| DELETE | `/api/v1/workspaces/{workspace_id}/invitations/{invitation_id}` | Revoke Invite |
| GET | `/api/v1/workspaces/{workspace_id}/members` | Members |
| PATCH / DELETE | `/api/v1/workspaces/{workspace_id}/members/{member_id}` | Change Member / Remove Member |

### Workspace files

| Method | Route | Operation |
| --- | --- | --- |
| GET / POST | `/api/v1/workspaces/{workspace_id}/files` | List Files / Upload |
| GET | `/api/v1/workspaces/{workspace_id}/files/{file_id}` | Download |

### Workspaces

| Method | Route | Operation |
| --- | --- | --- |
| GET | `/api/v1/workspaces` | List Workspaces |
| GET | `/api/v1/workspaces/{workspace_id}/dashboard` | Dashboard |
| GET / POST | `/api/v1/workspaces/{workspace_id}/workflows` | List Workflows / Create Workflow |
| GET / PATCH / DELETE | `/api/v1/workspaces/{workspace_id}/workflows/{workflow_id}` | Get Workflow / Update Workflow / Delete Workflow |
