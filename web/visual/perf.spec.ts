import { expect, test } from '@playwright/test'

import { openStory, VIEWPORTS } from './helpers.ts'

interface Bench {
  run(options: {
    seconds: number
  }): Promise<{ bars: number; medianFrameMs: number; zoomedOutMedianFrameMs: number }>
}
type BenchWindow = { __chartBench?: Bench }

/**
 * Chart performance with 50,000 bars (run with `pnpm perf:chart`; it needs a real GPU-less
 * Chromium and takes about 10 s). Skipped in the normal screenshot run.
 */
test.skip(!process.env.CHART_PERF, 'Run with pnpm perf:chart')

test('pan and zoom 50,000 bars', async ({ page }) => {
  test.setTimeout(120_000)
  await page.setViewportSize(VIEWPORTS.desktop)
  await openStory(page, 'chart-performance--fifty-thousand-bars')
  await page.locator('[data-chart-ready="true"]').waitFor({ timeout: 60_000 })
  await page.waitForFunction(() => (window as unknown as BenchWindow).__chartBench !== undefined)
  const result = await page.evaluate(() =>
    (window as unknown as BenchWindow).__chartBench!.run({ seconds: 5 }),
  )
  console.log(`CHART_PERF ${JSON.stringify(result)}`)
  test.info().annotations.push({ type: 'chart-perf', description: JSON.stringify(result) })
  expect(result.bars).toBeGreaterThanOrEqual(50_000)
  // Headless Docker rasterises in software, so the bar is looser than the 16.7 ms target.
  expect.soft(result.medianFrameMs).toBeLessThanOrEqual(18)
  // Below 1 px a bar the chart conflates and, with live ticks, runs about 20 ms: known weak spot.
  expect.soft(result.zoomedOutMedianFrameMs).toBeLessThanOrEqual(25)
})
