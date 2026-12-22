import { expect, test } from '@playwright/test'

import { openStory, VIEWPORTS } from './helpers.ts'

interface Frames {
  frames: number
  medianMs: number
  p95Ms: number
}
interface Bench {
  run(options: { seconds: number; panes: 'default' | 'all' }): Promise<{
    bars: number
    pan: Frames
  }>
}
type BenchWindow = { __chartBench?: Bench }

/**
 * Chart performance with 50,000 bars (run with `pnpm perf:chart`; it takes about 40 s). Skipped
 * in the normal screenshot run. It runs on the real clock: Playwright's fake clock quantises
 * animation frames to 16 ms and would hide the real frame times.
 */
test.skip(!process.env.CHART_PERF, 'Run with pnpm perf:chart')

test('pan and zoom 50,000 bars', async ({ page }) => {
  test.setTimeout(180_000)
  await page.setViewportSize(VIEWPORTS.desktop)
  await openStory(page, 'chart-performance--fifty-thousand-bars', { fakeClock: false })
  await page.locator('[data-chart-ready="true"]').waitFor({ timeout: 60_000 })
  await page.waitForFunction(() => (window as unknown as BenchWindow).__chartBench !== undefined)
  for (const panes of ['default', 'all'] as const) {
    const result = await page.evaluate(
      (p) => (window as unknown as BenchWindow).__chartBench!.run({ seconds: 4, panes: p }),
      panes,
    )
    console.log(`CHART_PERF ${JSON.stringify(result)}`)
    test
      .info()
      .annotations.push({ type: `chart-perf-${panes}`, description: JSON.stringify(result) })
    expect(result.bars).toBeGreaterThanOrEqual(50_000)
    // Panning and zooming without ticks is gated; the cost of a tick is recorded, not gated.
    // Headless Docker rasterises in software, so the bars are looser than 60 fps.
    expect.soft(result.pan.medianMs, `${panes} panes: median frame`).toBeLessThanOrEqual(18)
    expect.soft(result.pan.p95Ms, `${panes} panes: p95 frame`).toBeLessThanOrEqual(50)
  }
})
