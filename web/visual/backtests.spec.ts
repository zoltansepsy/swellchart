import { expect, test, type Page } from '@playwright/test'

import {
  openStory,
  settle,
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
  /** What to wait for before the shot: the chart drawing, or content that loads late. */
  ready: 'chart' | ((page: Page) => Promise<void>)
  fullPage?: boolean
}

const BOTH: ViewportName[] = ['phone', 'desktop']
const ALL: ViewportName[] = ['phone', 'tablet', 'desktop']
const DESKTOP: ViewportName[] = ['desktop']
const THEMES: Theme[] = ['dark', 'light']
const DARK: Theme[] = ['dark']

const heading = (name: string | RegExp) => async (page: Page) => {
  await page.getByRole('heading', { name }).first().waitFor()
}
const text = (value: string | RegExp) => async (page: Page) => {
  await page.getByText(value).first().waitFor()
}
const dialog = async (page: Page) => {
  await page.getByRole('alertdialog').waitFor()
}

/** The report's code and its trades load late, and its charts are drawn once measured. */
const report = async (page: Page) => {
  await page.getByRole('heading', { name: 'Key figures' }).waitFor()
  await page.getByRole('img', { name: /Running total in times the risk/ }).waitFor()
  await page.getByRole('img', { name: /ranking against outcome/ }).waitFor()
}
const emptyReport = async (page: Page) => {
  await page.getByText('No closed trades, so there is no curve.').waitFor()
}
const fit = async (page: Page) => {
  await page.getByRole('heading', { name: 'Curves with the tuned weights' }).waitFor()
  await page
    .getByRole('img', { name: /curve and test years/ })
    .first()
    .waitFor()
  await page
    .getByRole('img', { name: /curve and test years/ })
    .last()
    .waitFor()
}

const SHOTS: Shot[] = [
  {
    story: 'backtests-report--full',
    viewports: ALL,
    themes: THEMES,
    ready: report,
    fullPage: true,
  },
  {
    story: 'backtests-report--full',
    viewports: DESKTOP,
    themes: DARK,
    palette: 'colorblind',
    ready: report,
    fullPage: true,
  },
  {
    story: 'backtests-report--one-year',
    viewports: BOTH,
    themes: THEMES,
    ready: report,
    fullPage: true,
  },
  {
    story: 'backtests-report--no-plans',
    viewports: BOTH,
    themes: DARK,
    ready: emptyReport,
    fullPage: true,
  },
  {
    story: 'backtests-runs--default',
    viewports: BOTH,
    themes: THEMES,
    ready: text(/Finished/),
    fullPage: true,
  },
  {
    story: 'backtests-runs--empty',
    viewports: BOTH,
    themes: DARK,
    ready: text(/About/),
    fullPage: true,
  },
  {
    story: 'backtests-runs--trimmed',
    viewports: BOTH,
    themes: DARK,
    ready: text(/There is 1m price data only from/),
    fullPage: true,
  },
  {
    story: 'backtests-runs--loading',
    viewports: DESKTOP,
    themes: DARK,
    ready: heading('Backtests'),
  },
  {
    story: 'backtests-runs--error',
    viewports: DESKTOP,
    themes: DARK,
    ready: text('The backtest store did not answer'),
  },
  {
    story: 'backtests-run--running',
    viewports: BOTH,
    themes: THEMES,
    ready: heading(/Backtest #/),
    fullPage: true,
  },
  {
    story: 'backtests-run--failed',
    viewports: BOTH,
    themes: DARK,
    ready: heading('The backtest failed'),
    fullPage: true,
  },
  {
    story: 'backtests-run--waiting-for-another',
    viewports: BOTH,
    themes: DARK,
    ready: text(/Another backtest is running/),
  },
  {
    story: 'backtests-calibration--fit-tuned',
    viewports: BOTH,
    themes: THEMES,
    ready: fit,
    fullPage: true,
  },
  {
    story: 'backtests-calibration--stale',
    viewports: BOTH,
    themes: DARK,
    ready: text(/No longer valid/),
    fullPage: true,
  },
  { story: 'backtests-start-dialog--with-15-m', viewports: DESKTOP, themes: DARK, ready: dialog },
  {
    story: 'backtests-calibration--apply-with-weights',
    viewports: DESKTOP,
    themes: DARK,
    ready: dialog,
  },
  { story: 'backtests-calibration--undo-dialog', viewports: DESKTOP, themes: DARK, ready: dialog },
  // The measured figure where members meet it.
  {
    story: 'scenarios-screen--calibrated',
    viewports: BOTH,
    themes: DARK,
    ready: text(/214 cases/),
  },
  {
    story: 'scenarios-details--calibrated',
    viewports: DESKTOP,
    themes: DARK,
    ready: text(/214 past/),
  },
  { story: 'chart-scenarios--calibrated', viewports: DESKTOP, themes: DARK, ready: 'chart' },
  {
    story: 'plans-details--calibrated',
    viewports: BOTH,
    themes: DARK,
    ready: text(/96 past plans/),
  },
]

for (const { story, viewports, themes, palette = 'standard', ready, fullPage } of SHOTS) {
  for (const viewport of viewports) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}, ${palette}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme, palette })
        if (ready === 'chart') await settle(page)
        else await ready(page)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme, palette), { fullPage })
      })
    }
  }
}
