import { expect, test } from '@playwright/test'

import { openStory, VIEWPORTS } from './helpers.ts'

interface Frames {
  frames: number
  medianMs: number
  p95Ms: number
  over25Ms: number
}

const MAX_SHARE = 0.8
const MAX_P95_MS = 50
interface Bench {
  run(options: { seconds: number; panes: 'default' | 'all' }): Promise<{
    bars: number
    pan: Frames
    scenarioMarks: { updateAllViews: unknown; draw: unknown } | null
    planMarks: { updateAllViews: unknown; draw: unknown } | null
  }>
}
type BenchWindow = { __chartBench?: Bench }

/**
 * Chart performance with 50,000 bars (run with `pnpm perf:chart`; it takes about 40 s). Skipped
 * in the normal screenshot run. It runs on the real clock: Playwright's fake clock quantises
 * animation frames to 16 ms and would hide the real frame times.
 */
test.skip(!process.env.CHART_PERF, 'Run with pnpm perf:chart')

// The same chart with and without every overlay (wave counts, gaps, FVGs, pivots, a plan), in one run: the difference is the layer's
// cost, free of the day-to-day noise of a shared machine. `marks` are the layer's own User Timing
// measures (updateAllViews and draw) during the pan run.
const STORIES = [
  { id: 'chart-performance--fifty-thousand-bars-no-overlays', label: 'without overlays' },
  { id: 'chart-performance--fifty-thousand-bars', label: 'with overlays' },
] as const

for (const story of STORIES)
  test(`pan and zoom 50,000 bars ${story.label}`, async ({ page }) => {
    test.setTimeout(180_000)
    await page.setViewportSize(VIEWPORTS.desktop)
    await openStory(page, story.id, { fakeClock: false })
    await page.locator('[data-chart-ready="true"]').waitFor({ timeout: 60_000 })
    await page.waitForFunction(() => (window as unknown as BenchWindow).__chartBench !== undefined)
    for (const panes of ['default', 'all'] as const) {
      const result = await page.evaluate(
        (p) => (window as unknown as BenchWindow).__chartBench!.run({ seconds: 4, panes: p }),
        panes,
      )
      console.log(`CHART_PERF ${story.label} ${JSON.stringify(result)}`)
      test.info().annotations.push({
        type: `chart-perf-${story.label}-${panes}`,
        description: JSON.stringify(result),
      })
      expect(result.bars).toBeGreaterThanOrEqual(50_000)
      // Panning and zooming without ticks is gated; the cost of a tick is recorded, not gated.
      // Frame times fall on the 16.7 ms vsync grid, so the median is a cliff (16.7 or 33.3 ms) and
      // is not gated: the share of frames over 25 ms and the p95 are. Software rendering in the
      // container is slower than a GPU, so the thresholds are about 1.5 times the worst of three runs.
      const share = result.pan.over25Ms / Math.max(1, result.pan.frames)
      expect
        .soft(share, `${story.label}, ${panes} panes: share of frames over 25 ms`)
        .toBeLessThanOrEqual(MAX_SHARE)
      expect
        .soft(result.pan.p95Ms, `${story.label}, ${panes} panes: p95 frame`)
        .toBeLessThanOrEqual(MAX_P95_MS)
    }
  })

/**
 * What the market overlays cost: the same story with and without them, interleaved over three
 * rounds in one run (`CHART_PERF_COMPARE=1 CHART_PERF=1`). Recorded, not gated.
 */
test('overlay cost, on and off', async ({ page }) => {
  test.skip(!process.env.CHART_PERF_COMPARE, 'Run with CHART_PERF_COMPARE=1')
  test.setTimeout(600_000)
  await page.setViewportSize(VIEWPORTS.desktop)
  const stories = {
    on: 'chart-performance--fifty-thousand-bars',
    off: 'chart-performance--fifty-thousand-bars-no-overlays',
  } as const
  for (let round = 1; round <= 3; round++) {
    for (const mode of round % 2 === 1 ? (['on', 'off'] as const) : (['off', 'on'] as const)) {
      await openStory(page, stories[mode], { fakeClock: false })
      await page.locator('[data-chart-ready="true"]').waitFor({ timeout: 60_000 })
      await page.waitForFunction(
        () => (window as unknown as BenchWindow).__chartBench !== undefined,
      )
      for (const panes of ['default', 'all'] as const) {
        const result = await page.evaluate(
          (p) => (window as unknown as BenchWindow).__chartBench!.run({ seconds: 4, panes: p }),
          panes,
        )
        console.log(
          `CHART_COMPARE ${JSON.stringify({ round, overlays: mode, panes, ...result.pan })}`,
        )
      }
    }
  }
})
