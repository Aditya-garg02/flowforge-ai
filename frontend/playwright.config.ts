import { defineConfig, devices } from '@playwright/test'

const baseURL = process.env.FLOWFORGE_BASE_URL ?? 'http://127.0.0.1:3000'
const origin = new URL(baseURL)
const localCA = process.env.FLOWFORGE_TEST_LOCAL_CA === '1'
if (localCA && (origin.protocol !== 'https:' || !['localhost', '127.0.0.1'].includes(origin.hostname))) {
  throw new Error('FLOWFORGE_TEST_LOCAL_CA is only for a loopback HTTPS test stack.')
}

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  workers: 2,
  reporter: 'list',
  use: {
    baseURL,
    ignoreHTTPSErrors: localCA,
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: devices['Desktop Chrome'] }],
})
