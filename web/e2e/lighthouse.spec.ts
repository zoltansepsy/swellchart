import { cpSync } from 'node:fs'

import { chromium, expect, test } from '@playwright/test'

import { ACCEPT_OWN_CERTIFICATE, lighthouse, summary } from '../scripts/lighthouse-run.mjs'
import { firstSignIn, NO_EXCHANGES, seed } from './helpers.ts'

/**
 * The load time of a signed-in screen (README, "Load time"): `E2E_LIGHTHOUSE=1 pnpm e2e lighthouse`.
 * E2E_LIGHTHOUSE_DIRS=a,b measures builds made with the same environment in turns (absolute paths),
 * each copied over the served folder before its run.
 */
test.skip(!process.env.E2E_LIGHTHOUSE, 'run with E2E_LIGHTHOUSE=1')

const DEBUG_PORT = 9334

test('Lighthouse on the signed-in chart', async ({ baseURL }, testInfo) => {
  const runs = Number(process.env.PERF_RUNS ?? 5)
  const dirs = process.env.E2E_LIGHTHOUSE_DIRS?.split(',') ?? ['dist-e2e']
  test.setTimeout(runs * dirs.length * 90_000 + 120_000)
  const admin = seed<{ email: string; password: string }>('prepare')
  // Lighthouse opens its own tab: only a persistent profile gives it the signed-in session.
  const context = await chromium.launchPersistentContext(testInfo.outputPath('profile'), {
    args: [...NO_EXCHANGES, ACCEPT_OWN_CERTIFICATE, `--remote-debugging-port=${DEBUG_PORT}`],
    baseURL,
    ignoreHTTPSErrors: true,
  })
  const results = dirs.map(() => [] as Awaited<ReturnType<typeof lighthouse>>[])
  try {
    const page = context.pages()[0] ?? (await context.newPage())
    await firstSignIn(page, admin.email, admin.password, 'e2e-admin-password-1')
    const cdp = await context.newCDPSession(page)
    for (let round = 0; round < runs; round++) {
      for (const [i, dir] of dirs.entries()) {
        await page.goto('about:blank')
        // Copied over, never removed first: the server is running. Hashed names do not clash.
        if (dirs.length > 1) cpSync(dir, 'dist-e2e', { recursive: true, force: true })
        // A first visit with a session: nothing cached, and no service worker to answer for the
        // server. The session itself is in local storage, which is kept.
        await cdp.send('Network.clearBrowserCache')
        await cdp.send('Storage.clearDataForOrigin', {
          origin: new URL(baseURL!).origin,
          storageTypes: 'service_workers,cache_storage',
        })
        const result = await lighthouse(`${baseURL}/chart`, DEBUG_PORT, ['--disable-storage-reset'])
        expect(result.url).toContain('/chart')
        results[i]!.push(result)
        console.log(`  ${round + 1} ${dir} ${JSON.stringify(result)}`)
      }
    }
  } finally {
    await context.close()
  }
  for (const [i, dir] of dirs.entries()) console.log(`${dir} /chart: ${summary(results[i]!)}`)
})
