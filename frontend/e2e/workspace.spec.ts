import { expect, test } from '@playwright/test'
import { register } from './register'

test('registers, creates, edits, searches and deletes a persisted workflow, then signs in again', async ({ page }) => {
  const { email, password } = await register(page)
  await expect(page.getByText('No activity yet')).toBeVisible()
  await page.getByRole('link', { name: 'New workflow' }).click()
  const create = page.getByRole('dialog', { name: 'New workflow' })
  await create.getByLabel('Workflow name').fill('Browser import')
  await create.getByLabel('Description').fill('Validate the real API connection')
  await create.getByRole('button', { name: 'Create workflow' }).click()
  await expect(page.getByRole('heading', { name: 'Browser import' })).toBeVisible()
  await page.getByLabel('Workflow name').fill('Browser invoice import')
  await page.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('heading', { name: 'Browser invoice import' })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Browser invoice import' })).toBeVisible()
  await page.getByRole('link', { name: 'All workflows' }).click()
  await page.getByRole('searchbox', { name: 'Search workflows' }).fill('missing')
  await expect(page.getByText('No matching workflows')).toBeVisible()
  await page.getByRole('button', { name: 'Clear search' }).click()
  await page.getByRole('link', { name: /Browser invoice import/ }).click()
  await page.getByRole('button', { name: 'Delete workflow' }).click()
  await page.getByRole('dialog', { name: 'Delete workflow?' }).getByRole('button', { name: 'Delete workflow' }).click()
  await expect(page.getByText('No workflows yet')).toBeVisible()
  await page.getByRole('link', { name: 'Overview', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Recent activity' })).toBeVisible()
  await expect(page.locator('.events').getByText('Deleted', { exact: false })).toBeVisible()

  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible()
  await page.goto('/workflows')
  await expect(page).toHaveURL(/\/login$/)
  await page.getByLabel('Email address').fill(email)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
  await expect(page.locator('.events').getByText('Deleted', { exact: false })).toBeVisible()
})

test('supports mobile navigation and keyboard commands without horizontal overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await register(page)
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await page.getByRole('navigation').getByRole('link', { name: 'Workflows' }).click()
  await expect(page.getByRole('heading', { name: 'Workflows', exact: true })).toBeVisible()
  await page.keyboard.press('Control+k')
  const commands = page.getByRole('dialog', { name: 'Commands' })
  await commands.getByRole('textbox', { name: 'Filter commands' }).fill('overview')
  await commands.getByRole('textbox', { name: 'Filter commands' }).press('Enter')
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
})

test('publishes a DAG, inspects its output and skipped tasks, and cancels a running version', async ({ page }) => {
  test.setTimeout(60_000)
  await register(page)
  await page.getByRole('link', { name: 'New workflow' }).click()
  const create = page.getByRole('dialog', { name: 'New workflow' })
  await create.getByLabel('Workflow name').fill('Execution test')
  await create.getByRole('button', { name: 'Create workflow' }).click()
  await page.getByRole('button', { name: 'Publish version' }).click()
  const publish = page.getByRole('dialog', { name: 'Publish workflow version' })
  await publish.getByLabel('Load sample').selectOption('conditional-report')
  await expect(publish.getByLabel('Definition JSON')).toHaveValue(/approved_text/)
  await publish.getByRole('button', { name: 'Publish version' }).click()
  await page.getByRole('button', { name: 'Run workflow' }).click()
  const runOne = page.getByRole('dialog', { name: 'Run version 1' })
  await runOne.getByLabel('Workflow input JSON').fill('{"approved":true,"message":"browser report"}')
  await runOne.getByRole('button', { name: 'Start execution' }).click()
  await expect(page.getByRole('button', { name: 'original_text skipped' })).toBeVisible({ timeout: 15_000 })
  await page.getByRole('button', { name: 'record succeeded' }).click()
  await expect(page.locator('.task-inspection').getByText('The approval report was generated.')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Workflow data' })).toBeVisible()
  await expect(page.locator('.run-data').getByText(/BROWSER REPORT/)).toBeVisible()

  await page.getByRole('link', { name: 'Back to workflow' }).click()
  await expect(page.getByRole('heading', { name: 'Execution history' })).toBeVisible()
  await page.getByRole('button', { name: 'Publish version' }).click()
  await publish.getByLabel('Definition JSON').fill('{"nodes":[{"id":"pause","type":"delay","config":{"seconds":20}}]}')
  await publish.getByRole('button', { name: 'Publish version' }).click()
  await expect(page.getByRole('combobox', { name: 'Version' })).toHaveValue('2')
  await page.getByRole('button', { name: 'Run workflow' }).click()
  await page.getByRole('dialog', { name: 'Run version 2' }).getByRole('button', { name: 'Start execution' }).click()
  await expect(page.getByRole('button', { name: 'pause running' })).toBeVisible({ timeout: 15_000 })
  await page.getByRole('button', { name: 'Cancel execution' }).click()
  await page.getByRole('dialog', { name: 'Cancel execution?' }).getByRole('button', { name: 'Cancel execution' }).click()
  await expect(page.getByRole('button', { name: 'pause cancelled' })).toBeVisible({ timeout: 15_000 })
})

test('opens live worker and queue pages and controls a run from workspace history', async ({ page }) => {
  test.setTimeout(60_000)
  await register(page)
  await page.getByRole('navigation').getByRole('link', { name: 'Workers' }).click()
  await expect(page.getByRole('heading', { name: 'Workers' })).toBeVisible()
  await expect(page.getByRole('row').filter({ hasText: 'online' }).first()).toBeVisible()
  await page.getByRole('navigation').getByRole('link', { name: 'Task queues' }).click()
  await expect(page.getByRole('heading', { name: 'Compute' })).toBeVisible()
  await page.getByRole('button', { name: 'Dead letters' }).click()
  await expect(page.getByRole('heading', { name: 'No dead letters' })).toBeVisible()

  await page.getByRole('navigation').getByRole('link', { name: 'Overview' }).click()
  await page.getByRole('link', { name: 'New workflow' }).click()
  const create = page.getByRole('dialog', { name: 'New workflow' })
  await create.getByLabel('Workflow name').fill('Distributed browser test')
  await create.getByRole('button', { name: 'Create workflow' }).click()
  await page.getByRole('button', { name: 'Publish version' }).click()
  const publish = page.getByRole('dialog', { name: 'Publish workflow version' })
  await publish.getByLabel('Definition JSON').fill('{"nodes":[{"id":"delay","type":"delay","config":{"seconds":8}}]}')
  await publish.getByRole('button', { name: 'Publish version' }).click()
  await page.getByRole('button', { name: 'Run workflow' }).click()
  await page.getByRole('dialog', { name: 'Run version 1' }).getByRole('button', { name: 'Start execution' }).click()
  await page.getByRole('button', { name: 'Pause', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Resume', exact: true })).toBeVisible()
  await page.getByRole('navigation').getByRole('link', { name: 'Execution history' }).click()
  await page.getByLabel('Status').selectOption('paused')
  await page.getByRole('link', { name: 'Distributed browser test' }).click()
  await page.getByRole('button', { name: 'Resume', exact: true }).click()
  await expect(page.getByRole('button', { name: 'delay succeeded' })).toBeVisible({ timeout: 20_000 })
  await expect(page.getByRole('heading', { name: 'Delivery attempts' })).toBeVisible()
})

test('builds, versions, imports, exports and runs a workflow in the visual editor', async ({ page }) => {
  test.setTimeout(90_000)
  await register(page)
  await page.getByRole('link', { name: 'New workflow' }).click()
  const create = page.getByRole('dialog', { name: 'New workflow' })
  await create.getByLabel('Workflow name').fill('Visual editor test')
  await create.getByRole('button', { name: 'Create workflow' }).click()
  await page.getByRole('link', { name: 'Open builder' }).click()
  await expect(page.getByRole('heading', { name: 'Node library' })).toBeVisible()
  await page.getByRole('button', { name: 'Manual Trigger', exact: true }).click()
  await expect(page.locator('.react-flow__node')).toHaveCount(1)
  await page.getByLabel('Search nodes').fill('json parser')
  await page.getByRole('button', { name: 'JSON Parser', exact: true }).dragTo(page.getByTestId('workflow-canvas'), {
    targetPosition: { x: 220, y: 125 },
  })
  await expect(page.locator('.react-flow__node')).toHaveCount(2)
  const inspector = page.getByRole('complementary', { name: 'Inspector' })
  await expect(inspector.getByRole('alert').filter({ hasText: 'incoming connections' })).toBeVisible()
  await inspector.getByRole('button', { name: 'Test node' }).click()
  await page.getByLabel('Incoming values (JSON array)').fill(JSON.stringify(['{"ok":true}']))
  await page.getByRole('button', { name: 'Run test' }).click()
  await expect(page.getByTestId('test-output')).toContainText('"ok": true')
  await page.getByRole('button', { name: 'Close dialog' }).click()
  await page.getByRole('button', { name: 'Auto-layout', exact: true }).click()
  const outputHandle = page.locator('[data-testid^="canvas-node-manual_trigger"] .react-flow__handle.source')
  const inputHandle = page.locator('[data-testid^="canvas-node-json_parser"] .react-flow__handle.target')
  await outputHandle.click()
  await inputHandle.click()
  await expect(page.locator('.react-flow__edge')).toHaveCount(1)
  await page.locator('[data-testid^="canvas-node-json_parser"]').click()

  await page.getByRole('button', { name: 'Duplicate selection' }).click()
  await expect(page.locator('.react-flow__node')).toHaveCount(3)
  await page.getByRole('button', { name: 'Undo', exact: true }).click()
  await expect(page.locator('.react-flow__node')).toHaveCount(2)
  await page.getByRole('button', { name: 'Redo', exact: true }).click()
  await expect(page.locator('.react-flow__node')).toHaveCount(3)
  await page.getByRole('button', { name: 'Undo', exact: true }).click()
  await expect(page.getByText('Draft saved', { exact: true })).toBeVisible()
  await page.reload()
  await expect(page.locator('.react-flow__node')).toHaveCount(2)

  const workflow = {
    nodes: [
      { id: 'start', type: 'manual_trigger', label: 'Start' },
      { id: 'select', type: 'json_transform', config: { path: '/payload' } },
      { id: 'parse', type: 'json_parser' },
      { id: 'save', type: 'json_generate', config: { name: 'result' } },
    ],
    edges: [
      { source: 'start', target: 'select' },
      { source: 'select', target: 'parse' },
      { source: 'parse', target: 'save' },
    ],
    input_schema: { payload: { type: 'string' } },
    output_schema: { artifact: { type: 'object', node: 'save' } },
  }
  await page.getByLabel('Workflow JSON file').setInputFiles({
    name: 'visual.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(workflow)),
  })
  await page.getByRole('button', { name: 'Replace draft' }).click()
  await page.getByRole('button', { name: 'Auto-layout', exact: true }).click()
  await expect(page.getByTestId('canvas-node-save')).toBeVisible()
  await page.getByRole('button', { name: 'Validate', exact: true }).click()
  await expect(page.getByText('Workflow is valid', { exact: true })).toBeVisible()
  const exportEvent = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export JSON' }).click()
  expect((await exportEvent).suggestedFilename()).toBe('Visual-editor-test.json')
  await page.getByRole('button', { name: 'Publish', exact: true }).click()
  await expect(page.getByText('Version 1 published')).toBeVisible()
  await page.getByRole('button', { name: 'Versions · v1', exact: true }).click()
  await page.getByRole('button', { name: /Version 1/ }).click()
  await expect(page.getByRole('button', { name: 'Restore version 1' })).toBeVisible()
  await page.getByRole('button', { name: 'Close dialog' }).click()

  await page.getByRole('button', { name: 'Run', exact: true }).click()
  await page.getByLabel('Workflow inputs (JSON)').fill(JSON.stringify({ payload: '{"ok":true}' }))
  await page.getByRole('button', { name: 'Start execution' }).click()
  await expect(page.getByTestId('canvas-node-save').getByText('succeeded')).toBeVisible({ timeout: 20_000 })
  await page.getByTestId('canvas-node-save').click()
  await expect(page.getByTestId('node-inputs')).toContainText('"ok": true')
  await expect(page.getByTestId('node-output')).toContainText('result.json')
  const artifact = page.waitForEvent('download')
  await page.getByRole('link', { name: 'Download result.json' }).click()
  expect((await artifact).suggestedFilename()).toBe('result.json')
  await page.getByRole('button', { name: 'Duplicate workflow', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Visual editor test (copy)' })).toBeVisible()
  await expect(page.locator('.react-flow__node')).toHaveCount(4)
  await expect(page.getByRole('button', { name: 'Run', exact: true })).toBeDisabled()
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
})

test('deploys a webhook and an interval schedule that execute on workers', async ({ page, request }) => {
  test.setTimeout(70_000)
  await register(page)
  await page.getByRole('link', { name: 'New workflow' }).click()
  const create = page.getByRole('dialog', { name: 'New workflow' })
  await create.getByLabel('Workflow name').fill('Automated starts')
  await create.getByRole('button', { name: 'Create workflow' }).click()
  await page.getByRole('link', { name: 'Open builder' }).click()
  await page.getByLabel('Workflow JSON file').setInputFiles({
    name: 'automated.json', mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify({
      nodes: [
        { id: 'hook', type: 'webhook_trigger' },
        { id: 'timer', type: 'schedule_trigger', config: { interval_seconds: 10 } },
        { id: 'join', type: 'merge' },
      ],
      edges: [{ source: 'hook', target: 'join' }, { source: 'timer', target: 'join' }],
      input_schema: { source: { type: 'string' } },
      output_schema: { result: { type: 'array', node: 'join' } },
    })),
  })
  await page.getByRole('button', { name: 'Replace draft' }).click()
  await page.getByRole('button', { name: 'Publish', exact: true }).click()
  await expect(page.getByText('Version 1 published')).toBeVisible()
  await page.getByRole('button', { name: 'Trigger deployments' }).click()
  const dialog = page.getByRole('dialog', { name: 'Trigger deployments' })
  await dialog.getByLabel('Trigger node').selectOption('hook')
  await dialog.getByRole('button', { name: 'Deploy trigger' }).click()
  await expect(dialog.getByText('webhook · enabled')).toBeVisible()
  const endpoint = (await dialog.locator('code').textContent())!
  const secret = (await dialog.locator('pre').textContent())!
  const accepted = await request.post(endpoint, { headers: { Authorization: `Bearer ${secret}` }, data: { source: 'webhook' } })
  expect(accepted.status()).toBe(202)
  const workflowUrl = page.url().replace('/builder', '')
  const workspace = (await (await page.request.get('/api/v1/auth/me')).json()).workspaces[0].id
  const workflowId = workflowUrl.split('/').at(-1)
  const workflowApi = `/api/v1/workspaces/${workspace}/workflows/${workflowId}`
  const hookRun = await accepted.json()
  try {
    await dialog.getByLabel('Trigger node').selectOption('timer')
    await dialog.getByLabel('Configured inputs (JSON)').fill('{"source":"schedule"}')
    await dialog.getByRole('button', { name: 'Deploy trigger' }).click()
    await expect(dialog.getByText('schedule · enabled')).toBeVisible()
    await expect.poll(async () => {
      const detail = await page.request.get(`/api/v1/workspaces/${workspace}/executions/${hookRun.id}`)
      const data = await detail.json()
      return data.status === 'succeeded' && data.tasks.find((task: { node_id: string; status: string }) => task.node_id === 'timer')?.status
    }, { timeout: 20_000 }).toBe('skipped')
    await expect.poll(async () => {
      const history = await (await page.request.get(`${workflowApi}/executions`)).json()
      return history.some((run: { id: string; status: string }) => run.id !== hookRun.id && run.status === 'succeeded')
    }, { timeout: 22_000 }).toBe(true)
    await dialog.locator('.forge-list-item').filter({ hasText: 'schedule · enabled' }).getByRole('button', { name: 'Disable' }).click()
    await expect(dialog.getByText('schedule · disabled')).toBeVisible()
  } finally {
    const result = await page.request.get(`${workflowApi}/triggers`)
    if (result.ok()) {
      for (const trigger of await result.json()) {
        if (trigger.enabled) await page.request.delete(`${workflowApi}/triggers/${trigger.id}`, { headers: { 'X-FlowForge-Request': '1' } })
      }
    }
  }
})

test('monitors parallel execution over WebSocket, reconnects, and shows measured analytics', async ({ page }) => {
  test.setTimeout(75_000)
  await page.addInitScript(() => {
    const sockets: WebSocket[] = []
    const Original = window.WebSocket
    window.WebSocket = class extends Original {
      constructor(url: string | URL, protocols?: string | string[]) {
        super(url, protocols)
        sockets.push(this)
      }
    }
    Object.assign(window, { monitorSockets: sockets })
  })
  await register(page)
  await page.getByRole('link', { name: 'New workflow' }).click()
  const create = page.getByRole('dialog', { name: 'New workflow' })
  await create.getByLabel('Workflow name').fill('Parallel timeline')
  await create.getByRole('button', { name: 'Create workflow' }).click()
  await page.getByRole('button', { name: 'Publish version' }).click()
  const publish = page.getByRole('dialog', { name: 'Publish workflow version' })
  await publish.getByLabel('Definition JSON').fill(JSON.stringify({
    nodes: [
      { id: 'one', type: 'delay', config: { seconds: 5 } },
      { id: 'two', type: 'delay', config: { seconds: 5 } },
      { id: 'join', type: 'merge' },
    ],
    edges: [{ source: 'one', target: 'join' }, { source: 'two', target: 'join' }],
  }))
  await publish.getByRole('button', { name: 'Publish version' }).click()
  await page.getByRole('button', { name: 'Run workflow' }).click()
  await page.getByRole('button', { name: 'Start execution' }).click()
  const timeline = page.getByRole('region', { name: 'Execution monitoring' })
  await expect(timeline.getByText('Live updates')).toBeVisible()
  await page.evaluate(() => {
    const sockets = (window as Window & { monitorSockets?: WebSocket[] }).monitorSockets ?? []
    sockets.at(-1)?.close(4001, 'Test reconnect')
  })
  await expect.poll(() => page.evaluate(() => (window as Window & { monitorSockets?: WebSocket[] }).monitorSockets?.length ?? 0)).toBeGreaterThan(1)
  await expect(timeline.getByText('Live updates')).toBeVisible()
  await expect(timeline.getByText('3 / 3 tasks', { exact: false })).toBeVisible({ timeout: 20_000 })
  await expect(timeline.locator('.timeline-track')).toHaveCount(3)
  await timeline.getByText('Live structured logs').click()
  await expect(timeline.getByText(/task.succeeded/).first()).toBeVisible()
  await page.getByRole('link', { name: 'Overview', exact: true }).click()
  // Analytics are persisted asynchronously after the execution stream closes.
  // Poll the scoped dashboard instead of racing the final aggregate write.
  await expect.poll(() => page.getByText('100.0%', { exact: true }).count(), { timeout: 10_000 }).toBeGreaterThan(0)
  await page.getByLabel('Time window').selectOption('30')
  await expect(page.getByRole('heading', { name: 'Execution trends' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Parallel timeline', exact: true })).toBeVisible()
})

test('previews a timezone-aware cron schedule and records it in the trigger console', async ({ page }) => {
  await register(page)
  await page.getByRole('link', { name: 'New workflow' }).click()
  const create = page.getByRole('dialog', { name: 'New workflow' })
  await create.getByLabel('Workflow name').fill('Morning calendar')
  await create.getByRole('button', { name: 'Create workflow' }).click()
  await page.getByRole('button', { name: 'Publish version' }).click()
  const publish = page.getByRole('dialog', { name: 'Publish workflow version' })
  await publish.getByLabel('Definition JSON').fill('{"nodes":[{"id":"timer","type":"schedule_trigger"}]}')
  await publish.getByRole('button', { name: 'Publish version' }).click()
  await page.getByRole('link', { name: 'Open builder' }).click()
  await expect(page.getByRole('button', { name: 'Versions · v1', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Trigger deployments' }).click()
  const dialog = page.getByRole('dialog', { name: 'Trigger deployments' })
  await dialog.getByLabel('Trigger node').selectOption('timer')
  await dialog.getByLabel('Schedule frequency').selectOption('weekly')
  await dialog.getByLabel('IANA time zone').fill('Asia/Kolkata')
  await dialog.getByLabel('Day of week').selectOption('3')
  await dialog.getByRole('button', { name: 'Preview next runs' }).click()
  await expect(dialog.getByRole('listitem')).toHaveCount(5)
  await dialog.getByRole('button', { name: 'Deploy trigger' }).click()
  await expect(dialog.getByText('0 9 * * 3 · Asia/Kolkata')).toBeVisible()
  await dialog.getByRole('button', { name: 'History', exact: true }).click()
  await expect(dialog.getByText('No events for this deployment.')).toBeVisible()
  await dialog.getByRole('button', { name: 'Disable', exact: true }).click()
  await expect(dialog.getByText('schedule · disabled')).toBeVisible()
})

test('keeps the studios available with no credentials and reviews a mocked workflow proposal', async ({ page }) => {
  await register(page)
  await page.getByRole('link', { name: 'AI Workflow Studio' }).click()
  await expect(page.getByRole('heading', { name: 'AI Workflow Studio' })).toBeVisible()
  await expect(page.getByText('No AI provider is configured.', { exact: false })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Generate draft proposal' })).toBeDisabled()
  await page.route('**/ai/providers', (route) => route.fulfill({ json: {
    configuration_error: false, tools: {},
    providers: [{ id: 'fixture', kind: 'ollama', available: true, models: [{ name: 'test-model', input_price: null, output_price: null }] }],
  } }))
  const graph = { nodes: [{ id: 'manual', type: 'manual_trigger' }], edges: [] }
  await page.route('**/ai/generate', (route) => route.fulfill({ json: {
    id: 'mock', status: 'succeeded', kind: 'generation', provider: 'fixture', model: 'test-model',
    logs: [], estimated_cost: null, input_tokens: 20, output_tokens: 10, result: { graph, name: 'Reviewed report', explanation: 'Starts manually.', issues: [] },
  } }))
  await page.reload()
  await expect(page.getByLabel('Provider and model').first()).toBeEnabled()
  await page.getByLabel('Provider and model').first().selectOption('0')
  await page.getByLabel('Describe your workflow').fill('Start a manual report')
  await page.getByRole('button', { name: 'Generate draft proposal' }).click()
  await expect(page.getByLabel('Workflow preview (JSON)')).toHaveValue(/manual_trigger/)
  await expect(page.getByRole('region', { name: 'Proposed workflow graph' }).getByText('Manual Trigger')).toBeVisible()
  await expect(page.getByText('Starts manually.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Save as draft' })).toBeEnabled()
  await page.getByRole('link', { name: 'Agent Studio' }).click()
  await expect(page.getByRole('heading', { name: 'Agent configuration' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Agent history' })).toBeVisible()
  const pending = { id: 'fixture-approval', kind: 'agent', provider: 'fixture', model: 'test-model', status: 'approval_required',
    logs: [{ event: 'tool.requested', name: 'workflow_summary' }], estimated_cost: null, input_tokens: 20, output_tokens: 5,
    result: null, pending: { function: { name: 'workflow_summary', arguments: '{"workflow_id":"test-resource"}' } } }
  await page.route('**/agents/*/runs', (route) => route.fulfill({ json: pending }))
  await page.route('**/ai/history/fixture-approval/approval', (route) => {
    expect(route.request().postDataJSON()).toEqual({ approved: true })
    return route.fulfill({ json: { ...pending, status: 'succeeded', pending: null, result: { text: 'Approved fixture result' } } })
  })
  await page.getByLabel('Provider and model').first().selectOption('0')
  await page.getByLabel('Agent name').fill('Reviewed agent')
  await page.getByLabel('System instructions').fill('Inspect data with approval')
  await page.getByRole('button', { name: 'Create agent' }).click()
  await expect(page.getByRole('heading', { name: 'Run Reviewed agent · v1' })).toBeVisible()
  await page.getByLabel('Task prompt').fill('Inspect the reviewed data')
  await page.getByRole('button', { name: 'Run selected version' }).click()
  await expect(page.getByText('"workflow_id":"test-resource"', { exact: false })).toBeVisible()
  await page.getByRole('button', { name: 'Approve tool call' }).click()
  await expect(page.getByText('Approved fixture result')).toBeVisible()
})
