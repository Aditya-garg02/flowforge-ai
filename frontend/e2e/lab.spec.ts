import { execFileSync } from 'node:child_process'
import { resolve } from 'node:path'
import { expect, test } from '@playwright/test'
import { register } from './register'

test.use({ trace: 'off' })

test('the main workspace cannot start testing lab workloads', async ({ page }) => {
  test.skip(Boolean(process.env.FLOWFORGE_LAB_BROWSER), 'Main stack only')
  await register(page)
  await page.getByRole('link', { name: 'Systems Lab' }).click()
  await expect(page.getByRole('heading', { name: 'Distributed systems lab' })).toBeVisible()
  await expect(page.getByText('The testing lab is available on a designated lab stack.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Start experiment' })).toHaveCount(0)
})

test('an authorized operator can launch and cancel an isolated lab experiment', async ({ page }) => {
  test.skip(process.env.FLOWFORGE_LAB_BROWSER !== '1', 'Requires the dedicated lab console')
  await register(page)
  await page.getByRole('link', { name: 'Systems Lab' }).click()
  await expect(page.getByText('This account lacks a lab operator grant.')).toBeVisible()
  const me = await page.request.get('/api/v1/auth/me')
  const { user } = await me.json()
  const python = process.env.FLOWFORGE_TEST_PYTHON ?? 'python'
  const runner = resolve('..', 'benchmarks', 'cluster.py')
  execFileSync(python, [runner, 'grant', user.id], { stdio: 'pipe' })
  try {
    await page.getByRole('button', { name: 'Try again' }).click()
    await page.getByLabel('Scenario').selectOption('network_delay')
    await page.getByRole('button', { name: 'Start experiment' }).click()
    await expect(page.getByRole('progressbar', { name: 'Finished tasks' })).toBeVisible()
    await page.getByRole('button', { name: 'Cancel experiment' }).click()
    await expect(page.getByText(/cancelled ·/i)).toBeVisible({ timeout: 15000 })
    await expect(page.getByRole('button', { name: 'Start experiment' })).toBeEnabled()
  } finally {
    execFileSync(python, [runner, 'revoke', user.id], { stdio: 'pipe' })
  }
})
