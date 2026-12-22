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
  // The phone's strip and the conflict chip.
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
  {
    story: 'chart-conflict-chip--default',
    viewports: ['tablet'],
    themes: ['dark'],
    ready: async (page) => {
      await page.getByRole('button', { name: /^Conflict with/ }).waitFor()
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

test('the conflict chip opens its explanation', async ({ page }) => {
  await page.setViewportSize(VIEWPORTS.tablet)
  await openStory(page, 'chart-conflict-chip--default')
  await page.getByRole('button', { name: /^Conflict with/ }).click()
  await expect(page.getByText('Timeframes disagree')).toBeVisible()
  await expect(page).toHaveScreenshot(shotName('chart-conflict-chip--open', 'tablet', 'dark'))
})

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
