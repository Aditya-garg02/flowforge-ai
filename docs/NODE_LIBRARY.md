# Node library

The builder lists the same 47 registered node types used by the scheduler and workers. Each inspector shows the node’s configuration fields. The authenticated `GET /api/v1/node-types` route returns each node ID, description, enabled state, configuration schema, input schema, and named output ports. Connector nodes still require their documented credentials and destinations.

| Category | Available nodes | Configuration and behavior |
| --- | --- | --- |
| Triggers | Manual, Webhook, Schedule | Emit the declared workflow input object. Deploy webhook and schedule nodes from a published version using **Trigger deployments**. |
| Logic | Human Approval, If/Else, Switch, Filter, Merge, Delay, Logging | Human Approval waits for a workspace-authorized decision. If/Else and Filter evaluate JSON Pointer predicates. Switch maps names to distinct scalar values and falls back to `default`. Merge combines active inputs in edge order. Delay and Logging pass through their input. |
| Data | JSON Parser, JSON Transformation, CSV Reader, Excel Reader, Data Aggregation, Data Mapping, Sorting, Data Transformation | The parser reads JSON text. Transformation can select, parse, or stringify. Mapping selects and renames fields with JSON Pointers. Sorting is stable and requires uniformly numeric or uniformly string keys. Data Transformation provides predefined text and number operations. |
| HTTP | HTTP GET, POST, PUT, DELETE, HTTP Request | Configure an allowlisted HTTPS URL and a JSON or text response. Dedicated GET is a root. POST, PUT, and DELETE accept an optional input body. Responses expose `value`, `status`, and `content_type`. |
| Database | PostgreSQL Query, MySQL Query, SQLite Query | Read a single table using named columns, optional parameterized filters, one sort column, and a row limit up to 200. PostgreSQL and MySQL use a credential alias. SQLite reads an uploaded database reference. |
| Files | File Upload Input, PDF Text Extraction, CSV Generation, JSON Generation, PDF Report Generation | Provide or produce file references. Download generated files from the node inspector or **Workspace files**. |
| Communication | SMTP Email, Discord Webhook, Slack Webhook | Supply a credential alias and a configured message. An optional incoming string replaces the configured message. SMTP also uses a subject and an approved recipient. |
| AI-ready | Text Summarization, Text Classification, Structured Information Extraction, Document Analysis, Data Interpretation | Select an operator-configured provider and model. Inputs and outputs are bounded and validated. [AI setup](AI_STUDIO.md) |
| Integrations | GitHub Repository, Gmail Message Search, Google Sheets Read, Slack Bot Message, Connected REST Request, optional PDF Studio, ModelForge and CommerceIQ nodes | Use workspace connection aliases. See tested capabilities and setup in the [platform guide](PLATFORM.md). |

## Editing and testing

Drag a node to position it on the canvas, or select it in the library to add it. Connect the source handle to a destination input. Switch handles update when its case configuration changes. A join waits for every predecessor to finish and consumes matching successful outputs in connection order. Validation identifies disconnected, malformed, or cyclic graphs before publishing.

Draft edits save automatically after a short idle period. **Save draft** flushes them immediately. **Publish** validates and creates an immutable version. Restore from **Versions** to edit an earlier graph. A workflow copy starts with the current draft and its layout. Import and export use the same JSON structure, with optional `layout`, `input_schema`, and `output_schema` keys.

Use **Test node** to supply an array of sample incoming values and a sample workflow input object. The API accepts only local, side-effect-free handlers and applies a two-second attempt limit. To exercise a node with an external dependency or workspace file, publish a workflow and run it against a designated test resource.

## Scheduled and webhook starts

Publish the workflow, open **Trigger deployments**, and select the version and trigger node. Schedule intervals range from 10 to 86,400 seconds. Submit configured workflow inputs for a schedule. A late scheduler queues one catch-up run and advances to the next interval. Deployments stay pinned to their original version until disabled.

For a webhook deployment, copy the endpoint and one-time bearer token from the dialog. Send the workflow input object as JSON. A stable `Idempotency-Key` allows retries of the same request to return the existing execution. The endpoint allows 30 authorized requests per minute per deployment. Redeploying rotates the bearer token. The local Compose stack exposes it on loopback. A remote sender needs a separately configured HTTPS ingress.

## Workspace files

Upload from **Workspace files** and select the file in a **File Upload Input** node. Connect it to a reader or a SQLite query. Uploads are limited to 5 MiB each and 50 MiB per workspace. CSV requires a header and UTF-8. Excel reads cached values from `.xlsx` with a worksheet header. Both readers return up to 250 rows and support up to 40 columns.

PDF extraction reads embedded text from an unencrypted document of up to 2 MiB and 20 selected pages. PDF report generation formats text or JSON in a paginated standard-font report with Latin character coverage. Upload and generated downloads use attachment headers. CSV generation escapes formula-like cells.

## Worker credentials

Use **Integration Centre** for workspace-managed credentials. The vault takes precedence over the deployment aliases described below, and revocations block fallback for that alias. [Vault setup and rotation](PLATFORM.md#credential-vault)

Set `ENGINE_NODE_CREDENTIALS` on worker services. The following illustrates the JSON structure with placeholders. For the local Compose stack, put the compact JSON on one line in the ignored `.env`, inside single quotes, then recreate the workers.

```json
{
  "<workspace UUID>": {
    "reports": {
      "kind": "postgres",
      "host": "reports.example.com",
      "port": 5432,
      "database": "reports",
      "username": "<read-only user>",
      "password": "<password>",
      "schema_name": "public",
      "tables": ["daily_totals"],
      "tls": true
    },
    "mail": {
      "kind": "smtp",
      "host": "smtp.example.com",
      "username": "<SMTP user>",
      "password": "<password>",
      "sender": "reports@example.com",
      "recipients": ["recipient@example.com"]
    },
    "alerts": {"kind": "slack", "url": "<incoming Slack webhook URL>"},
    "team": {"kind": "discord", "url": "<incoming Discord webhook URL>"}
  }
}
```

For MySQL set `kind` to `mysql`, select the database through the credential, and use its port, usually 3306. Use an operator-approved destination and a dedicated account with SELECT privileges on the tables listed in the alias. Runtime queries use parameter binding, read-only sessions, timeout settings, and bounded results. SQLite uses a workspace upload in a read-only in-memory connection with a statement authorizer. [PostgreSQL client controls](https://www.postgresql.org/docs/17/runtime-config-client.html)

For Slack or Discord add `hooks.slack.com` or `discord.com` respectively to `ENGINE_HTTP_HOSTS`. SMTP requires implicit TLS on port 465 and an operator-approved recipient. HTTP mutations and communication tasks are treated as potentially side-effecting once they start. Credentials resolve within the worker and the inspector stores the alias.
