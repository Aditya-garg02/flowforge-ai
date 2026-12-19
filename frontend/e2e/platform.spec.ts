import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'
import { register } from './register'

test.use({ trace: 'off' })

test('creates a team, imports and runs a marketplace template, and verifies scoped API key usage', async ({ page }) => {
  test.setTimeout(75_000)
  await register(page)
  await page.getByRole('link', { name: 'Workspaces', exact: true }).click()
  await page.getByLabel('Team name').fill('Platform test team')
  await page.getByRole('button', { name: 'Create team' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Platform test team is available' })).toBeVisible()
  await page.getByLabel('Active workspace').selectOption({ label: 'Platform test team' })
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
  await page.getByRole('link', { name: 'Templates', exact: true }).click()
  await page.getByLabel('Search templates').fill('aggregation')
  await page.getByRole('button', { name: 'Preview template Data aggregation' }).click()
  await expect(page.getByRole('region', { name: 'Template workflow' }).getByText('Data Aggregation')).toBeVisible()
  await page.getByRole('button', { name: 'Import as draft' }).click()
  await expect(page.getByRole('heading', { name: 'Data aggregation', level: 1 })).toBeVisible()
  await page.getByRole('button', { name: 'Publish', exact: true }).click()
  await expect(page.getByText('Version 1 published')).toBeVisible()
  await page.getByRole('button', { name: 'Run', exact: true }).click()
  await page.getByLabel('Workflow inputs (JSON)').fill('{"values":[4,6,10]}')
  await page.getByRole('button', { name: 'Start execution' }).click()
  await expect(page.getByTestId('canvas-node-total').getByText('succeeded')).toBeVisible({ timeout: 16_000 })
  await page.getByRole('link', { name: 'Developer Centre' }).click()
  await page.getByLabel('Key name').fill('Template reader')
  await page.getByLabel('workflows:read').check()
  await page.getByRole('button', { name: 'Create API key' }).click()
  const secret = await page.getByRole('textbox', { name: 'New API key' }).inputValue()
  await page.getByRole('button', { name: 'Close dialog' }).click()
  const workspace = await page.getByLabel('Active workspace').inputValue()
  const allowed = await page.request.get(`/api/v1/workspaces/${workspace}/workflows`, { headers: { Authorization: `Bearer ${secret}` } })
  expect(allowed.status()).toBe(200)
  const denied = await page.request.post(`/api/v1/workspaces/${workspace}/workflows`, {
    headers: { Authorization: `Bearer ${secret}`, 'X-FlowForge-Request': '1' }, data: { name: 'Denied workflow' },
  })
  expect(denied.status()).toBe(403)
  await page.reload()
  await expect(page.getByLabel('Active workspace')).toHaveValue(workspace)
  await expect(page.getByRole('heading', { name: 'Developer Centre' })).toBeVisible()
  await expect(page.getByText('403 · Template reader', { exact: false })).toBeVisible()
  const keys = `/api/v1/workspaces/${workspace}/api-keys`
  const { keys: managed } = await (await page.request.get(keys)).json()
  const key = managed.find((item: { name: string }) => item.name === 'Template reader')
  expect((await page.request.delete(`${keys}/${key.id}`, { headers: { 'X-FlowForge-Request': '1' } })).status()).toBe(204)
})

test('keeps vault values private and holds downstream tasks for an explicit approval', async ({ page }) => {
  test.setTimeout(75_000)
  await register(page)
  await page.getByRole('link', { name: 'Integration Centre' }).click()
  const signing = page.locator('article').filter({ has: page.getByRole('heading', { name: 'GitHub webhook signing' }) })
  await expect(signing).toBeVisible()
  const workspace = (await (await page.request.get('/api/v1/auth/me')).json()).workspaces[0].id
  const availability = await (await page.request.get(`/api/v1/workspaces/${workspace}/connections`)).json()
  if (availability.vault_available) {
    await signing.getByRole('button', { name: 'Configure' }).click()
    const credential = page.getByRole('dialog', { name: 'Configure GitHub webhook signing' })
    const fixture = `fixture-${randomUUID()}`
    await credential.getByLabel('Credential alias').fill('github_hook')
    await credential.getByLabel('Token').fill(fixture)
    await credential.getByRole('button', { name: 'Save encrypted connection' }).click()
    await expect(signing.getByText('github_hook')).toBeVisible()
    await signing.getByRole('button', { name: 'Test', exact: true }).click()
    await expect(page.getByText('Configuration checked.', { exact: false })).toBeVisible()
    expect(JSON.stringify(await (await page.request.get(`/api/v1/workspaces/${workspace}/connections`)).json())).not.toContain(fixture)
  } else {
    await expect(page.getByText('The vault needs an operator-managed encryption key', { exact: false })).toBeVisible()
  }

  await page.getByRole('link', { name: 'Overview', exact: true }).click()
  await page.getByRole('link', { name: 'New workflow' }).click()
  const create = page.getByRole('dialog', { name: 'New workflow' })
  await create.getByLabel('Workflow name').fill('Reviewed operation')
  await create.getByRole('button', { name: 'Create workflow' }).click()
  await page.getByRole('button', { name: 'Publish version' }).click()
  const publish = page.getByRole('dialog', { name: 'Publish workflow version' })
  await publish.getByLabel('Definition JSON').fill(JSON.stringify({
    nodes: [{ id: 'review', type: 'human_approval', config: { prompt: 'Release this job?' } },
      { id: 'downstream', type: 'logging', config: { message: 'Approved job ran' } }],
    edges: [{ source: 'review', target: 'downstream' }],
  }))
  await publish.getByRole('button', { name: 'Publish version' }).click()
  await page.getByRole('button', { name: 'Run workflow' }).click()
  await page.getByRole('button', { name: 'Start execution' }).click()
  await expect(page.getByText('Release this job?')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByRole('button', { name: 'downstream pending' })).toBeVisible()
  await page.getByRole('button', { name: 'Approve operation' }).click()
  await expect(page.getByRole('button', { name: 'downstream succeeded' })).toBeVisible({ timeout: 15_000 })
})
