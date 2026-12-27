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
  /** Waits for something that appears just after the story mounts. */
  ready?: (page: Page) => Promise<void>
}

const ALL: ViewportName[] = ['desktop', 'tablet', 'phone']
const BOTH: ViewportName[] = ['phone', 'desktop']
const DESKTOP: ViewportName[] = ['desktop']
const THEMES: Theme[] = ['dark', 'light']
const DARK: Theme[] = ['dark']

const table = async (page: Page) => {
  await page.locator('[data-slot="table"], ul > li > div > button').first().waitFor()
}
const curve = async (page: Page) => {
  await page.locator('figure svg path').first().waitFor()
}
const chart = async (page: Page) => {
  await page.locator('[data-chart-ready="true"]').waitFor()
}
const reconciliation = async (page: Page) => {
  await page.getByRole('heading', { name: 'Seed list check' }).scrollIntoViewIfNeeded()
}

const SHOTS: Shot[] = [
  { story: 'gaps-screen--ledger', viewports: ALL, themes: THEMES, ready: table },
  { story: 'gaps-screen--ledger-late', viewports: BOTH, themes: DARK, ready: table },
  {
    story: 'gaps-screen--ledger-fvgs',
    viewports: ['desktop', 'tablet'],
    themes: DARK,
    ready: table,
  },
  { story: 'gaps-screen--ledger-selected', viewports: DESKTOP, themes: DARK, ready: table },
  { story: 'gaps-screen--statistics', viewports: BOTH, themes: THEMES, ready: curve },
  { story: 'gaps-screen--loading', viewports: BOTH, themes: DARK },
  { story: 'gaps-screen--empty', viewports: BOTH, themes: DARK },
  { story: 'gaps-screen--error', viewports: BOTH, themes: DARK },
  { story: 'gaps-drawer--default', viewports: DESKTOP, themes: THEMES, ready: table },
  { story: 'gaps-details--cme-gap', viewports: DESKTOP, themes: THEMES },
  { story: 'gaps-details--cme-gap', viewports: ['phone'], themes: DARK },
  { story: 'gaps-details--fvg', viewports: DESKTOP, themes: DARK },
  { story: 'gaps-details--untracked', viewports: DESKTOP, themes: DARK },
  { story: 'gaps-details--not-found', viewports: DESKTOP, themes: DARK },
  {
    story: 'gaps-stats--reconciliation',
    viewports: BOTH,
    themes: DARK,
    ready: async (page) => {
      await curve(page)
      await reconciliation(page)
    },
  },
  { story: 'chart-gaps--default', viewports: BOTH, themes: THEMES, ready: chart },
  {
    story: 'chart-gaps--default',
    viewports: DESKTOP,
    themes: DARK,
    palette: 'colorblind',
    ready: chart,
  },
  {
    story: 'chart-gaps--selected-gap',
    viewports: DESKTOP,
    themes: DARK,
    ready: async (page) => {
      await chart(page)
      // Selected after layout; the mark says the reveal has drawn.
      await page.locator('[data-gap-selected="true"]').waitFor({ state: 'attached' })
    },
  },
  { story: 'chart-gaps--zoomed-out', viewports: DESKTOP, themes: DARK, ready: chart },
  { story: 'chart-gaps--cme-chart', viewports: DESKTOP, themes: ['light'], ready: chart },
]

/** Two frames after the story is ready, so the chart (and a reveal) has drawn. */
async function settle(page: Page) {
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  )
}

for (const { story, viewports, themes, palette = 'standard', ready } of SHOTS) {
  for (const viewport of viewports) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}, ${palette}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme, palette })
        await ready?.(page)
        await settle(page)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme, palette))
      })
    }
  }
}

// A narrow tablet: the table loses the time and the fill bar, and no column is cut off.
test('gaps-screen--ledger at 768 px, dark', async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 1024 })
  await openStory(page, 'gaps-screen--ledger', { theme: 'dark', palette: 'standard' })
  await table(page)
  await settle(page)
  const over = await page
    .locator('[data-slot="table-container"]')
    .evaluate((el) => el.scrollWidth - el.clientWidth)
  expect(over).toBe(0)
  await expect(page).toHaveScreenshot('gaps-screen--ledger-768-dark.png')
})
