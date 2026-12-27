import { expect, test } from '@playwright/test'

import { openStory, VIEWPORTS } from './helpers.ts'
import { breakdown, record } from './profile.ts'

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
    labelMarks: { updateAllViews: unknown; draw: unknown } | null
    planMarks: { updateAllViews: unknown; draw: unknown } | null
  }>
}
interface WholeViewBench {
  wholeView(seconds: number): Promise<{ bars: number; visible: number; pan: Frames }>
}
interface ProfileBench {
  setUp(panes: 'default' | 'all'): Promise<void>
  pan(seconds: number): Promise<number>
  watch(seconds: number): Promise<number>
}
type BenchWindow = { __chartBench?: Bench & WholeViewBench & { profile: ProfileBench } }

/**
 * Chart performance with 50,000 bars (run with `pnpm perf:chart`; it takes about 40 s). Skipped
 * in the normal screenshot run. It runs on the real clock: Playwright's fake clock quantises
 * animation frames to 16 ms and would hide the real frame times.
 */
test.skip(!process.env.CHART_PERF, 'Run with pnpm perf:chart')

// The same chart with and without every overlay (wave counts, gaps, FVGs, pivots, a plan, a position, the trend strip), in one run: the difference is the layer's
// cost, free of the day-to-day noise of a shared machine. `marks` are the layer's own User Timing
// measures (updateAllViews and draw) during the pan run.
const STORIES = [
  { id: 'chart-performance--fifty-thousand-bars-no-overlays', label: 'without overlays' },
  { id: 'chart-performance--fifty-thousand-bars', label: 'with overlays' },
  // The label layer alone, asked for 60 labels (the pane has room for about half of them), to
  // hold against the chart without overlays.
  { id: 'chart-performance--fifty-thousand-bars&layer=labels', label: 'with 60 labels asked' },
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

// "Show the whole count": all of 5,000 bars in view, panned.
for (const story of STORIES)
  test(`pan with 5,000 bars in view ${story.label}`, async ({ page }) => {
    await page.setViewportSize(VIEWPORTS.desktop)
    await openStory(page, story.id, { fakeClock: false })
    await page.locator('[data-chart-ready="true"]').waitFor({ timeout: 60_000 })
    await page.waitForFunction(() => (window as unknown as BenchWindow).__chartBench !== undefined)
    const result = await page.evaluate(() =>
      (window as unknown as BenchWindow).__chartBench!.wholeView(4),
    )
    console.log(`CHART_PERF whole view ${story.label} ${JSON.stringify(result)}`)
    expect(result.visible).toBeGreaterThanOrEqual(5000)
    expect(result.pan.p95Ms).toBeLessThanOrEqual(MAX_P95_MS)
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

/**
 * Where a panning frame's time goes, with each overlay alone and all of them
 * (`CHART_PROFILE=1 CHART_PERF=1`, on a Storybook built with CHART_PROFILE=1): the scripted pan, and a
 * real drag with the pointer over the chart, which also runs hit testing and the crosshair.
 * Recorded, not gated.
 */
test('profile of a panning frame', async ({ page }) => {
  test.skip(!process.env.CHART_PROFILE, 'Run with CHART_PROFILE=1')
  test.setTimeout(900_000)
  await page.setViewportSize(VIEWPORTS.desktop)
  const cdp = await page.context().newCDPSession(page)
  const layers = (
    process.env.CHART_LAYERS ?? 'none,counts,gaps,pivots,plan,positions,trend,all'
  ).split(',')
  const rounds = Number(process.env.CHART_ROUNDS ?? 3)
  const seconds = 4

  const drag = async () => {
    const { width, height } = VIEWPORTS.desktop
    const frames = page.evaluate(
      (s) => (window as unknown as BenchWindow).__chartBench!.profile.watch(s),
      seconds,
    )
    await page.mouse.move(width * 0.3, height * 0.4)
    await page.mouse.down()
    const end = Date.now() + seconds * 1000
    // Back and forth across the chart, further right than left, so that the view moves into history.
    for (let i = 0; Date.now() < end; i++) {
      const phase = (i % 120) / 120
      const x = width * (0.3 + 0.4 * (phase < 0.75 ? phase / 0.75 : (1 - phase) / 0.25))
      await page.mouse.move(x, height * (0.4 + 0.05 * Math.sin(i / 10)))
      if (phase === 0 && i > 0) {
        await page.mouse.up()
        await page.mouse.move(width * 0.3, height * 0.4)
        await page.mouse.down()
      }
    }
    await page.mouse.up()
    return frames
  }

  for (let round = 1; round <= rounds; round++) {
    for (const layer of round % 2 === 1 ? layers : [...layers].reverse()) {
      for (const run of ['pan', 'drag'] as const) {
        await openStory(page, `chart-performance--fifty-thousand-bars&layer=${layer}`, {
          fakeClock: false,
        })
        await page.locator('[data-chart-ready="true"]').waitFor({ timeout: 60_000 })
        await page.waitForFunction(
          () => (window as unknown as BenchWindow).__chartBench !== undefined,
        )
        await page.evaluate(() =>
          (window as unknown as BenchWindow).__chartBench!.profile.setUp('all'),
        )
        await page.mouse.move(0, 0)
        const { frames, profile } = await record(cdp, () =>
          run === 'pan'
            ? page.evaluate(
                (s) => (window as unknown as BenchWindow).__chartBench!.profile.pan(s),
                seconds,
              )
            : drag(),
        )
        const result = breakdown(profile, frames)
        console.log(
          `CHART_PROFILE ${JSON.stringify({ round, layer, run, frames, ...result, top: undefined })}`,
        )
        if (layer === 'all' || round === 1)
          console.log(
            `CHART_PROFILE_TOP ${layer} ${run} round ${round}\n` +
              result.top.map(([name, ms]) => `  ${ms.toFixed(3)} ms  ${name}`).join('\n'),
          )
      }
    }
  }
})
