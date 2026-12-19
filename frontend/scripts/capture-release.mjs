import { randomUUID } from 'node:crypto'
import { mkdir, readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { chromium, expect } from '@playwright/test'

const url = new URL(process.env.FLOWFORGE_SCREENSHOT_URL ?? 'http://127.0.0.1:3000')
if (!['localhost', '127.0.0.1', '[::1]'].includes(url.hostname) || !['http:', 'https:'].includes(url.protocol) ||
    url.username || url.password || url.pathname !== '/' || url.search || url.hash) {
  throw new Error('Use the origin of a loopback-only release demo stack.')
}

const directory = fileURLToPath(new URL('../../docs/screenshots/', import.meta.url))
await mkdir(directory, { recursive: true })
const example = (name) => readFile(new URL(`../public/examples/${name}.json`, import.meta.url), 'utf8').then(JSON.parse)
const browser = await chromium.launch()
const context = await browser.newContext({
  baseURL: url.origin, viewport: { width: 1440, height: 1000 }, colorScheme: 'dark', reducedMotion: 'reduce',
  ignoreHTTPSErrors: url.protocol === 'https:' && process.env.FLOWFORGE_SCREENSHOT_LOCAL_CA === '1',
})
const page = await context.newPage()
const writes = { 'X-FlowForge-Request': '1' }

async function get(path) {
  const reply = await context.request.get(`/api/v1${path}`)
  if (!reply.ok()) throw new Error(`Demo GET ${path.split('/').at(-1)} returned ${reply.status()}.`)
  return reply.json()
}

async function post(path, data, status = 201) {
  const reply = await context.request.post(`/api/v1${path}`, { data, headers: writes })
  if (reply.status() !== status) throw new Error(`Demo POST ${path.split('/').at(-1)} returned ${reply.status()}.`)
  return reply.json()
}

async function view(path, name) {
  await page.goto(path)
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible()
  await page.evaluate(() => globalThis.document.fonts.ready)
}

async function picture(name) {
  await page.screenshot({ path: `${directory}${name}.png`, animations: 'disabled' })
}

try {
  const identity = await post('/auth/register', {
    display_name: 'Demo Operator', email: `release-demo-${randomUUID().slice(0, 8)}@example.com`,
    password: `Release-demo-${randomUUID()}`,
  })
  const ws = `/workspaces/${identity.workspaces[0].id}`
  async function workflow(name, description, graph) {
    const item = await post(`${ws}/workflows`, { name, description })
    const path = `${ws}/workflows/${item.id}`
    await post(`${path}/versions`, graph)
    return { id: item.id, path }
  }
  async function execute(item, input, terminal) {
    const run = await post(`${item.path}/executions`, { version: 1, inputs: input }, 202)
    await expect.poll(async () => (await get(`${ws}/executions/${run.id}`)).status, { timeout: 15000 }).toBe(terminal)
    return run.id
  }

  const revenue = await workflow('Revenue summary', 'Summarize sample amounts on two parallel branches.', await example('parallel-summary'))
  const approvals = await workflow('Quarterly report', 'Select the report text with a conditional branch.', await example('conditional-report'))
  const timed = await workflow('Timeout drill', 'Record a synthetic timeout in a short, isolated delay.', {
    nodes: [{ id: 'sample', label: 'Synthetic delay', type: 'delay', timeout_seconds: 0.05, config: { seconds: 0.25 } }],
  })
  await execute(approvals, { approved: true, message: 'quarterly readiness' }, 'succeeded')
  await execute(timed, {}, 'failed')
  const run = await execute(revenue, { amounts: [12, -4, 7, 0, 25] }, 'succeeded')

  await view('/', 'Overview')
  await expect(page.getByRole('heading', { name: 'Recent executions' })).toBeVisible()
  await picture('dashboard')
  await view(`/workflows/${revenue.id}/builder`, 'Revenue summary')
  await expect(page.getByTestId('workflow-canvas')).toBeVisible()
  await page.getByRole('button', { name: 'Auto-layout' }).click()
  await page.getByRole('button', { name: 'Fit canvas' }).click()
  await expect(page.getByText('Draft saved', { exact: true })).toBeVisible()
  await page.getByTestId('canvas-node-total').click()
  await picture('workflow-builder')
  await view(`/executions/${run}`, `Execution ${run.slice(0, 8)}`)
  await expect(page.getByText('Execution timeline')).toBeVisible()
  await expect(page.getByText('Live updates', { exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Task output' })).toBeVisible()
  await picture('execution-monitor')
  await view('/studio', 'AI Workflow Studio')
  await expect(page.getByText('No AI provider is configured.', { exact: false })).toBeVisible()
  await expect(page.getByText('No AI requests have been recorded.')).toBeVisible()
  await expect(page.getByText('No requests yet.')).toBeVisible()
  await picture('ai-studio')
  await view('/templates', 'Template Marketplace')
  await picture('template-marketplace')

  for (const [path, title] of [
    ['/workflows', 'Workflows'], ['/executions', 'Execution history'], ['/workers', 'Workers'],
    ['/queues', 'Task queues'], ['/agents', 'Agent Studio'], ['/integrations', 'Integration Centre'],
    ['/team', 'Workspaces'], ['/developer', 'Developer Centre'], ['/lab', 'Distributed systems lab'],
  ]) await view(path, title)

  await page.setViewportSize({ width: 390, height: 844 })
  await view('/', 'Overview')
  await page.getByRole('button', { name: 'Switch to light theme' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await picture('dashboard-light-mobile')
  console.log('Captured six release screenshots from a live workspace containing generated sample data.')
} finally {
  await browser.close()
}
