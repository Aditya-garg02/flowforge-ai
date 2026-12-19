import { randomUUID } from 'node:crypto'
import { expect } from '@playwright/test'
import type { Page } from '@playwright/test'

export async function register(page: Page) {
  const email = `browser-${randomUUID()}@example.com`
  const password = `Browser-test-${randomUUID()}`
  await page.goto('/register')
  await page.getByLabel('Display name').fill('Browser Test')
  await page.getByLabel('Email address').fill(email)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
  return { email, password }
}
