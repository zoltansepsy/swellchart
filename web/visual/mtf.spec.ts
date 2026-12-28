import { expect, test, type Page } from '@playwright/test'

import {
  openStory,
  shotName,
  VIEWPORTS,
  type Palette,
  type Theme,
  type ViewportName,
} from './helpers.ts'

interface Shot {
  story: string
  viewports: ViewportName[]
  themes: Theme[]
  palette?: Palette
  /** What to wait for before the shot. */
  ready: (page: Page) => Promise<void>
}

const DESKTOP: ViewportName[] = ['desktop']
const THEMES: Theme[] = ['dark', 'light']

/** All charts have drawn their data (a loading or failed analysis does not hold the charts back). */
const charts = (n: number) => async (page: Page) => {
  await page.waitForFunction(
    (count) => document.querySelectorAll('[data-chart-ready="true"]').length >= count,
    n,
  )
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  )
}
/** The inspector scrolled to its end: the whole tree, its score and its two buttons. */
const tree = async (page: Page) => {
  await page.getByRole('button', { name: 'Replay this count' }).scrollIntoViewIfNeeded()
}

const SHOTS: Shot[] = [
  { story: 'chart-timeframe-grid--default', viewports: DESKTOP, themes: THEMES, ready: charts(4) },
  {
    story: 'chart-timeframe-grid--default',
    viewports: DESKTOP,
    themes: ['dark'],
    palette: 'colorblind',
    ready: charts(4),
  },
  {
    story: 'chart-timeframe-grid--selected-tree',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: charts(4),
  },
  {
    story: 'chart-timeframe-grid--no-conflicts',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: charts(4),
  },
  {
    story: 'chart-timeframe-grid--three-conflicts',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: charts(4),
  },
  {
    story: 'chart-timeframe-grid--loading',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: charts(4),
  },
  {
    story: 'chart-timeframe-grid--analysis-error',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: charts(4),
  },
  {
    story: 'chart-timeframe-grid--not-analysed',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: charts(4),
  },
  {
    story: 'chart-timeframe-grid--counts-off',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: charts(4),
  },
  // Replay.
  { story: 'chart-replay--grid-replay', viewports: DESKTOP, themes: THEMES, ready: charts(4) },
  {
    story: 'chart-replay--single-replay',
    viewports: ['tablet'],
    themes: ['dark'],
    ready: charts(1),
  },
  {
    story: 'chart-replay--single-replay-phone',
    viewports: ['phone'],
    themes: ['dark'],
    ready: charts(1),
  },
  {
    story: 'chart-replay--replay-bar-states',
    viewports: ['phone', 'desktop'],
    themes: ['dark'],
    ready: async (page) => {
      await page.getByRole('region', { name: 'Replay' }).first().waitFor()
    },
  },
  // The phone's strip.
  {
    story: 'chart-timeframe-strip--default',
    viewports: ['phone'],
    themes: ['dark'],
    ready: async (page) => {
      await page
        .getByRole('radio', { name: /conflicts with/ })
        .first()
        .waitFor()
    },
  },
  // The inspector's tree.
  {
    story: 'scenarios-details--with-tree',
    viewports: DESKTOP,
    themes: THEMES,
    ready: tree,
  },
  {
    story: 'scenarios-details--with-tree',
    viewports: ['phone'],
    themes: ['dark'],
    ready: tree,
  },
]

for (const { story, viewports, themes, palette = 'standard', ready } of SHOTS) {
  for (const viewport of viewports) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}, ${palette}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme, palette })
        await ready(page)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme, palette))
      })
    }
  }
}

test('one crosshair on the grid shows on all four charts', async ({ page }) => {
  await page.setViewportSize(VIEWPORTS.desktop)
  await openStory(page, 'chart-timeframe-grid--default')
  await charts(4)(page)
  await page.mouse.move(360, 250)
  await page.mouse.move(380, 255)
  // Each chart's own readout says the hovered bar: four charts, four readouts.
  await expect(page.getByTestId('readout')).toHaveCount(4)
  await expect(page).toHaveScreenshot(shotName('chart-timeframe-grid--hover', 'desktop', 'dark'))
})

test('swiping the strip left moves to the next higher timeframe', async ({ page }) => {
  await page.setViewportSize(VIEWPORTS.phone)
  await openStory(page, 'chart-timeframe-strip--default')
  await expect(page.getByRole('radio', { name: /^1h/ })).toBeChecked()
  await page.mouse.move(300, 22)
  await page.mouse.down()
  await page.mouse.move(225, 24, { steps: 4 })
  await page.mouse.move(150, 24, { steps: 4 })
  await page.mouse.up()
  await expect(page.getByRole('radio', { name: /^4h/ })).toBeChecked()
})

// A grid chart's head keeps its height whatever stands under the pointer.
for (const width of [1056, 1280, 1440]) {
  test(`grid charts keep their height under the pointer at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 })
    await openStory(page, 'chart-timeframe-grid--default', 'dark', 'standard')
    await charts(4)(page)
    const heights = () =>
      page
        .locator('.tv-lightweight-charts')
        .evaluateAll((all) => all.map((c) => Math.round(c.getBoundingClientRect().height)))
    const before = await heights()
    const all = await page.locator('.tv-lightweight-charts').all()
    for (const chart of all) {
      const box = (await chart.boundingBox())!
      // Candles with short and long numbers, high and low, and the empty room right of them.
      for (const [x, y] of [
        [0.05, 0.2],
        [0.3, 0.8],
        [0.55, 0.4],
        [0.7, 0.6],
        [0.85, 0.3],
      ] as const) {
        await page.mouse.move(box.x + box.width * x, box.y + box.height * y)
        await page.evaluate(
          () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))),
        )
        expect(await heights()).toEqual(before)
      }
    }
    await page.mouse.move(2, 2)
    await expect.poll(heights).toEqual(before)
  })
}
