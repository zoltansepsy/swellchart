import { defineConfig, devices } from '@playwright/test'

import { NO_EXCHANGES } from './e2e/helpers.ts'

/**
 * The end-to-end run over the real stack (README, "End-to-end run"): the API and a production build
 * of the web app against the local Supabase. Run it with `pnpm e2e`, which sets the environment;
 * without it the API would read the developer's `.env`.
 */
if (!process.env.E2E_ENV) throw new Error('Run the end-to-end test with `pnpm e2e`')

// The load measurement wants HTTP/2, which browsers only speak over TLS.
const measuring = !!process.env.E2E_LIGHTHOUSE
const webUrl = `${measuring ? 'https' : 'http'}://127.0.0.1:${process.env.E2E_WEB_PORT}`

// Playwright stops its web servers on Ctrl-C only: end the same way on the other signals.
for (const signal of ['SIGTERM', 'SIGHUP'] as const) {
  process.once(signal, () => process.kill(process.pid, 'SIGINT'))
}

export default defineConfig({
  testDir: './e2e',
  outputDir: 'test-results/e2e',
  workers: 1,
  forbidOnly: !!process.env.CI,
  // Local Supabase limits sign-ins and code checks (30 per 5 minutes), so a failure is not retried.
  retries: 0,
  timeout: 180_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: webUrl,
    ignoreHTTPSErrors: measuring,
    locale: 'en-US',
    timezoneId: 'UTC',
    trace: 'retain-on-failure',
    launchOptions: { args: NO_EXCHANGES },
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      command: 'uv run swellchart-api',
      cwd: '../backend',
      url: `http://127.0.0.1:${process.env.E2E_API_PORT}/health`,
      env: { HOST: '127.0.0.1', PORT: process.env.E2E_API_PORT! },
      reuseExistingServer: false,
    },
    {
      command: `node scripts/serve-static.mjs dist-e2e ${process.env.E2E_WEB_PORT} --app${measuring ? ' --h2' : ''}`,
      url: `${webUrl}/`,
      ignoreHTTPSErrors: measuring,
      reuseExistingServer: false,
    },
  ],
})
