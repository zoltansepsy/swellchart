import { expect, test } from '@playwright/test'

import { openStory, VIEWPORTS } from './helpers.ts'

type Mode = 'pan' | 'crosshair' | 'replayForward' | 'replayBack'
interface Result {
  mode: Mode
  frames: number
  over25Share: number
  p95: number
  max: number
  steps?: number
}
type BenchWindow = {
  __gridBench?: { run(o: { seconds: number; mode: Mode }): Promise<Result> }
}

/**
 * Performance of the 2 × 2 grid (run with `pnpm perf:grid`). Skipped in the normal screenshot
 * run. It runs on the real clock: Playwright's fake clock quantises animation frames.
 * Software rendering in the container is slower than a GPU: the thresholds are about 1.5 times
 * the worst of three runs there (pan and forward replay: p95 50 ms, backward replay 67 ms,
 * crosshair 17 ms). The heap is the page's JS heap after all four runs, with 108,000 bars loaded.
 */
test.skip(!process.env.CHART_PERF, 'Run with pnpm perf:grid')

const GATES: Record<Mode, { maxShare?: number; p95: number }> = {
  pan: { maxShare: 0.8, p95: 75 },
  crosshair: { p95: 50 },
  replayForward: { p95: 75 },
  replayBack: { p95: 150 },
}

test('four charts: pan, crosshair and replay frame times', async ({ page }) => {
  test.setTimeout(240_000)
  await page.setViewportSize(VIEWPORTS.desktop)
  await openStory(page, 'chart-grid-performance--four-charts', { fakeClock: false })
  await page.waitForFunction(
    () => document.querySelectorAll('[data-chart-ready="true"]').length >= 4,
    undefined,
    { timeout: 90_000 },
  )
  await page.waitForFunction(() => (window as unknown as BenchWindow).__gridBench !== undefined)
  for (const mode of ['pan', 'crosshair', 'replayForward', 'replayBack'] as const) {
    const result = await page.evaluate(
      (m) => (window as unknown as BenchWindow).__gridBench!.run({ seconds: 4, mode: m }),
      mode,
    )
    console.log(`GRID_PERF ${JSON.stringify(result)}`)
    test.info().annotations.push({ type: `grid-perf-${mode}`, description: JSON.stringify(result) })
    const gate = GATES[mode]
    if (gate.maxShare !== undefined)
      expect
        .soft(result.over25Share, `${mode}: share of frames over 25 ms`)
        .toBeLessThanOrEqual(gate.maxShare)
    expect.soft(result.p95, `${mode}: p95 frame`).toBeLessThanOrEqual(gate.p95)
  }
  const heapMb = await page.evaluate(
    () =>
      (performance as unknown as { memory: { usedJSHeapSize: number } }).memory.usedJSHeapSize /
      2 ** 20,
  )
  console.log(`GRID_PERF heapMb=${heapMb.toFixed(0)}`)
  expect.soft(heapMb, 'JS heap in MB').toBeLessThanOrEqual(400)
})
