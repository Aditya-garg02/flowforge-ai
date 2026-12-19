import { expect, test } from '@playwright/test'
import { register } from './register'

test('persists a keyboard-selected theme through the dashboard and integrations', async ({ page }) => {
  await register(page)
  const darkBackground = await page.locator('html').evaluate((element) => getComputedStyle(element).backgroundColor)
  const toggle = page.getByRole('button', { name: 'Switch to light theme' })
  await toggle.focus()
  await page.keyboard.press('Enter')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  const lightBackground = await page.locator('html').evaluate((element) => getComputedStyle(element).backgroundColor)
  expect(lightBackground).not.toBe(darkBackground)
  await page.getByRole('link', { name: 'Integration Centre' }).click()
  await expect(page.getByRole('heading', { name: 'Integration Centre' })).toBeVisible()
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.getByRole('button', { name: 'Switch to dark theme' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
})

test('shows an explicit closed registration state', async ({ page }) => {
  await page.route('**/api/v1/auth/registration', (route) => route.fulfill({ json: { enabled: false } }))
  await page.goto('/register')
  await expect(page.getByRole('heading', { name: 'Registration is closed' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Create account' })).toHaveCount(0)
  await page.getByRole('link', { name: 'Sign in' }).click()
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeEnabled()
  await expect(page.getByRole('link', { name: 'Create an account' })).toHaveCount(0)
})

test('loads Swagger and its API schema from the console origin', async ({ page }) => {
  const origins = new Set<string>()
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.protocol === 'http:' || url.protocol === 'https:') origins.add(url.origin)
  })
  const response = await page.goto('/api/docs')
  expect(response?.status()).toBe(200)
  await expect(page.locator('.swagger-ui .opblock').first()).toBeVisible()
  expect([...origins]).toEqual([new URL(page.url()).origin])
  expect(response?.headers()['content-security-policy']).not.toContain('cdn.jsdelivr.net')
})
