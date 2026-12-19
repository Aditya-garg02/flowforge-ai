# PowerShell API example

With the Compose stack running, use a registered development account. The `WebSession` retains its HTTP cookie for the next request.

```powershell
$api = 'http://127.0.0.1:8000/api/v1'
$headers = @{ 'X-FlowForge-Request' = '1' }
$credential = Get-Credential -Message 'Enter your FlowForge AI email and password'
$login = @{
  email = $credential.UserName
  password = $credential.GetNetworkCredential().Password
} | ConvertTo-Json
try {
  $identity = Invoke-RestMethod "$api/auth/login" -Method Post -SessionVariable flowForgeSession `
    -Headers $headers -ContentType 'application/json' -Body $login
} finally {
  Remove-Variable login, credential -ErrorAction SilentlyContinue
}
$workspaceId = $identity.workspaces[0].id
Invoke-RestMethod "$api/workspaces/$workspaceId/workflows?limit=10" -WebSession $flowForgeSession
```

## Runnable workflow samples

| Sample definition | Workflow inputs | Expected output |
| --- | --- | --- |
| [Conditional report](../frontend/public/examples/conditional-report.json) | `{"approved":true,"message":"quarterly report"}` | `{"report":["QUARTERLY REPORT"]}`. With `approved` false, the report retains the original text. |
| [Parallel summary](../frontend/public/examples/parallel-summary.json) | `{"amounts":[12,-4,7,0]}` | `{"positive_total":19,"count":4}`. Two root paths compute the total and count independently. |
| [Triage report](triage-report.json) | `{"ticket":"{\"severity\":\"urgent\",\"title\":\"Follow up\"}"}` | Parses text, selects a named Switch branch, and saves the ticket as a downloadable JSON artifact. |
| [Scheduled totals](scheduled-totals.json) | `{"amounts":[4,1,5]}` | Deploy the timer from a published version. The output contains total `10` and a PDF artifact. Disable the deployment to stop future runs. |

To open these in the visual editor, create a workflow, choose **Open builder**, and use **Import JSON**. Publish a version before running or deploying it. The [node library](../docs/NODE_LIBRARY.md) covers configuration and trigger setup.

From the repository root, run this after the sign-in snippet to create and execute the conditional sample. The `executionId` remains valid after the script exits.

```powershell
$workflowUrl = "$api/workspaces/$workspaceId/workflows"
$draft = Invoke-RestMethod $workflowUrl -WebSession $flowForgeSession -Method Post `
  -Headers $headers -ContentType 'application/json' -Body '{"name":"Conditional report example"}'
$definition = Get-Content -Raw -LiteralPath .\frontend\public\examples\conditional-report.json
$version = Invoke-RestMethod "$workflowUrl/$($draft.id)/versions" -WebSession $flowForgeSession -Method Post `
  -Headers $headers -ContentType 'application/json' -Body $definition
$inputBody = @{ version = $version.number; inputs = @{ approved = $true; message = 'quarterly report' } } | ConvertTo-Json
$run = Invoke-RestMethod "$workflowUrl/$($draft.id)/executions" -WebSession $flowForgeSession -Method Post `
  -Headers $headers -ContentType 'application/json' -Body $inputBody
$executionId = $run.id
$runUrl = "$api/workspaces/$workspaceId/executions/$executionId"
for ($attempt = 0; $attempt -lt 30; $attempt++) {
  $result = Invoke-RestMethod $runUrl -WebSession $flowForgeSession
  if ($result.status -in 'succeeded', 'failed', 'cancelled') { break }
  Start-Sleep -Milliseconds 500
}
$result.output_data
(Invoke-RestMethod "$runUrl/tasks/record" -WebSession $flowForgeSession).logs
Invoke-RestMethod "$api/auth/logout" -Method Post -Headers $headers -WebSession $flowForgeSession
```

## Definition reference

Each node has an `id` and `type` and can set `config`, `priority`, `timeout_seconds`, or `retries`. An edge names `source` and `target` nodes. It forwards the source’s `value` by default. Set `port` to select another output, or `when` to select a conditional result. A destination receives all active values in the order its edges appear in the definition.

| Node type | Configuration and behavior |
| --- | --- |
| `manual_trigger` | Root that emits the declared workflow input object. |
| `http_request` | `url`, `method` (`GET` or `POST`), and `response_format` (`json` or `text`). Optional input provides the POST body. Additional ports include `status` and `content_type`. |
| `data_transform` | `operation` of `identity`, `uppercase`, `lowercase`, `trim`, or `number` on one value. |
| `conditional` | A `path` JSON Pointer, an `operator` of `exists`, `eq`, `ne`, `gt`, `gte`, `lt`, or `lte`, and an optional comparison `value`. Downstream edges use `when: true` or `when: false`. |
| `filter` | The same predicate options as `conditional`, applied to each element of one array. |
| `merge` | `strategy` of `array` or `object`. Object merges apply an ordered shallow merge. |
| `delay` | `seconds` from 0 to 60. Passes the optional input through, or uses workflow inputs as a root. |
| `json_transform` | `operation` of `select`, `parse`, or `stringify`, with an optional `path` JSON Pointer. |
| `aggregate` | `operation` of `count`, `sum`, `min`, `max`, or `average` on one array. |
| `logging` | A configured `message` and `level`. Logs the message and forwards the optional input or root workflow input. |

Workflow input fields declare `type` and optional `required`. Workflow output fields also bind a `node` and optionally its `port`. Supported types are `any`, `null`, `boolean`, `number`, `string`, `array`, and `object`. Optional outputs from skipped branches are omitted. The authenticated `/api/v1/node-types` endpoint provides the registry’s configuration and data schemas.

The [HTTPS sample](../frontend/public/examples/https-status.json) uses `example.com`. To run it, put `ENGINE_HTTP_HOSTS=["example.com"]` in the local `.env`, recreate the worker with `docker compose up --detach worker`, then publish the definition and run it with `{}`. The output contains the HTTP status. Use an operator-approved destination and see the [HTTP security controls](../docs/SECURITY.md#workflow-execution).
