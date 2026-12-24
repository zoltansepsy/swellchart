import { cpSync } from 'node:fs'

import { chromium, expect, test, type BrowserContext, type Page } from '@playwright/test'

import { ACCEPT_OWN_CERTIFICATE } from '../scripts/lighthouse-run.mjs'
import { firstSignIn, NO_EXCHANGES, seed } from './helpers.ts'

/**
 * When things appear on a slow phone, timed in the browser with the network and the processor
 * really slowed (README, "Load time"): `E2E_LIGHTHOUSE=1 pnpm e2e load`. It reports what
 * Lighthouse does not: the sign-in form for a signed-out visitor on each way in, and the first
 * candles of a member's chart. E2E_LIGHTHOUSE_DIRS as for lighthouse.spec.ts.
 */
test.skip(!process.env.E2E_LIGHTHOUSE, 'run with E2E_LIGHTHOUSE=1')

/** Bytes a second and milliseconds. `slow 4G` is Lighthouse's phone profile. */
const NETWORKS = {
  '4G': { latency: 170, downloadThroughput: 9e6 / 8, uploadThroughput: 9e6 / 8 },
  'slow 4G': { latency: 562.5, downloadThroughput: 1_474_560 / 8, uploadThroughput: 675_000 / 8 },
}
const PHONE = { viewport: { width: 412, height: 823 }, isMobile: true, hasTouch: true }

type Marks = Partial<Record<'fcp' | 'lcp' | 'form' | 'candles', number>>

/** Runs in the page: notes when each thing is first painted, in ms from the navigation. */
function watch() {
  const marks: Marks = {}
  Object.assign(window, { marks })
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) marks.lcp = entry.startTime
  }).observe({ type: 'largest-contentful-paint', buffered: true })
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) {
      if (entry.name === 'first-contentful-paint') marks.fcp = entry.startTime
    }
  }).observe({ type: 'paint', buffered: true })
  const wanted = { form: 'input[type="password"]', candles: '[data-chart-ready="true"]' } as const
  const found = new Set<string>()
  new MutationObserver(() => {
    for (const name of ['form', 'candles'] as const) {
      if (found.has(name) || !document.querySelector(wanted[name])) continue
      found.add(name)
      // The task after the next frame's callbacks: the frame with it has been painted.
      requestAnimationFrame(() => setTimeout(() => (marks[name] = performance.now())))
    }
  }).observe(document, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ['data-chart-ready'],
  })
}

/** Opens the address with nothing cached and returns what it took until `until` was painted. */
async function visit(
  context: BrowserContext,
  page: Page,
  network: keyof typeof NETWORKS,
  path: string,
  until: 'form' | 'candles',
): Promise<Marks> {
  const cdp = await context.newCDPSession(page)
  await cdp.send('Network.enable')
  await cdp.send('Network.clearBrowserCache')
  await cdp.send('Storage.clearDataForOrigin', {
    origin: new URL(test.info().project.use.baseURL!).origin,
    storageTypes: 'service_workers,cache_storage',
  })
  await cdp.send('Network.emulateNetworkConditions', { offline: false, ...NETWORKS[network] })
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 })
  await page.addInitScript(watch)
  await page.goto(path, { waitUntil: 'commit' })
  const marks = () => page.evaluate(() => (window as unknown as { marks: Marks }).marks)
  await expect.poll(async () => (await marks())?.[until], { timeout: 60_000 }).toBeDefined()
  // A larger paint may still follow.
  await page.waitForTimeout(1000)
  return marks()
}

function median(values: number[]) {
  const sorted = [...values].sort((a, b) => a - b)
  const middle = Math.floor(sorted.length / 2)
  return sorted.length % 2 ? sorted[middle]! : (sorted[middle - 1]! + sorted[middle]!) / 2
}

test('load times in a throttled browser', async ({ baseURL }, testInfo) => {
  const runs = Number(process.env.PERF_RUNS ?? 5)
  const dirs = process.env.E2E_LIGHTHOUSE_DIRS?.split(',') ?? ['dist-e2e']
  test.setTimeout(runs * dirs.length * 240_000 + 120_000)
  const admin = seed<{ email: string; password: string }>('prepare')
  const options = {
    ...PHONE,
    args: [...NO_EXCHANGES, ACCEPT_OWN_CERTIFICATE],
    baseURL,
    ignoreHTTPSErrors: true,
  }
  const member = await chromium.launchPersistentContext(testInfo.outputPath('profile'), options)
  const visitor = await chromium.launch({ args: options.args })
  const results = new Map<string, Marks[]>()
  const note = (name: string, marks: Marks) => {
    results.set(name, [...(results.get(name) ?? []), marks])
  }
  try {
    const first = member.pages()[0] ?? (await member.newPage())
    await firstSignIn(first, admin.email, admin.password, 'e2e-admin-password-1')
    await first.goto('about:blank')
    for (let round = 0; round < runs; round++) {
      for (const network of Object.keys(NETWORKS) as (keyof typeof NETWORKS)[]) {
        for (const dir of dirs) {
          // Copied over, never removed first: the server is running. Hashed names do not clash.
          if (dirs.length > 1) cpSync(dir, 'dist-e2e', { recursive: true, force: true })
          for (const path of ['/sign-in', '/', '/chart']) {
            const context = await visitor.newContext(options)
            const page = await context.newPage()
            note(
              `${dir} ${network} signed out ${path}`,
              await visit(context, page, network, path, 'form'),
            )
            await context.close()
          }
          const page = await member.newPage()
          note(
            `${dir} ${network} member /chart`,
            await visit(member, page, network, '/chart', 'candles'),
          )
          await page.close()
        }
      }
      console.log(`  round ${round + 1} of ${runs}`)
    }
  } finally {
    await member.close()
    await visitor.close()
  }
  for (const [name, all] of [...results].sort(([a], [b]) => a.localeCompare(b))) {
    const figures = (['fcp', 'lcp', 'form', 'candles'] as const)
      .filter((key) => all.every((marks) => marks[key] !== undefined))
      .map((key) => {
        const values = all.map((marks) => marks[key]!)
        const [low, high] = [Math.min(...values), Math.max(...values)]
        return `${key} ${Math.round(median(values))} (${Math.round(low)}–${Math.round(high)})`
      })
    console.log(`${name}: ${figures.join(', ')}`)
  }
})
