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
  /** What to wait for before the shot: the chart drawing, or a landmark in the page. */
  ready: 'chart' | ((page: Page) => Promise<void>)
  /** The whole page: for a card taller than the window, or one that scrolls itself. */
  fullPage?: boolean
}

const BOTH: ViewportName[] = ['phone', 'desktop']
const ALL: ViewportName[] = ['phone', 'tablet', 'desktop']
const DESKTOP: ViewportName[] = ['desktop']
const THEMES: Theme[] = ['dark', 'light']

const root = (page: Page) => page.locator('#storybook-root')
const screen = async (page: Page) => {
  await page.getByRole('heading', { level: 1, name: 'Trade plans' }).waitFor()
  await root(page)
    .locator('ul > li, [role="status"]:not(.sr-only), [role="alert"], h2')
    .first()
    .waitFor()
}
const details = async (page: Page) => {
  await root(page).locator('article, [role="status"], h2').first().waitFor()
}
/** The open form takes the focus, which scrolls to it: a shot taken earlier shows another part. */
const form = async (page: Page) => {
  await details(page)
  await root(page).locator('form input:focus').waitFor()
}
const ruler = async (page: Page) => {
  await root(page).locator('[role="img"]').first().waitFor()
}
const drawer = async (page: Page) => {
  await root(page).locator('table, h2').first().waitFor()
}

const SHOTS: Shot[] = [
  { story: 'plans-screen--default', viewports: ALL, themes: THEMES, ready: screen },
  {
    story: 'plans-screen--default',
    viewports: DESKTOP,
    themes: ['dark'],
    palette: 'colorblind',
    ready: screen,
  },
  { story: 'plans-screen--guard-warning', viewports: DESKTOP, themes: THEMES, ready: screen },
  { story: 'plans-screen--no-equity', viewports: ['phone'], themes: ['dark'], ready: screen },
  { story: 'plans-screen--loading', viewports: BOTH, themes: ['dark'], ready: screen },
  { story: 'plans-screen--empty', viewports: BOTH, themes: ['dark'], ready: screen },
  { story: 'plans-screen--error', viewports: BOTH, themes: ['dark'], ready: screen },
  { story: 'plans-empty--not-following', viewports: BOTH, themes: ['dark'], ready: details },
  { story: 'plans-empty--likelihood-too-high', viewports: BOTH, themes: ['dark'], ready: details },
  { story: 'plans-empty--waiting', viewports: BOTH, themes: ['dark'], ready: details },
  { story: 'plans-details--default', viewports: DESKTOP, themes: THEMES, ready: details },
  { story: 'plans-details--default', viewports: ['phone'], themes: ['dark'], ready: details },
  { story: 'plans-details--short', viewports: DESKTOP, themes: ['light'], ready: details },
  { story: 'plans-details--taken', viewports: DESKTOP, themes: ['dark'], ready: details },
  {
    story: 'plans-details--ended-with-warnings',
    viewports: ['phone'],
    themes: ['dark'],
    ready: details,
  },
  {
    story: 'plans-details--journal-form',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: form,
    // Whatever the focus scrolled to, the whole card is in the shot.
    fullPage: true,
  },
  {
    story: 'plans-risk-ruler--gallery',
    viewports: DESKTOP,
    themes: THEMES,
    ready: ruler,
    // Every case at every width.
    fullPage: true,
  },
  {
    story: 'plans-risk-ruler--gallery',
    viewports: DESKTOP,
    themes: ['dark'],
    palette: 'colorblind',
    ready: ruler,
    fullPage: true,
  },
  { story: 'plans-drawer--default', viewports: DESKTOP, themes: THEMES, ready: drawer },
  { story: 'chart-plans--perp', viewports: DESKTOP, themes: THEMES, ready: 'chart' },
  { story: 'chart-plans--perp', viewports: ['phone'], themes: ['dark'], ready: 'chart' },
  {
    story: 'chart-plans--perp',
    viewports: DESKTOP,
    themes: ['dark'],
    palette: 'colorblind',
    ready: 'chart',
  },
  { story: 'chart-plans--spot', viewports: DESKTOP, themes: ['dark'], ready: 'chart' },
  { story: 'chart-plans--short', viewports: DESKTOP, themes: ['dark'], ready: 'chart' },
  {
    story: 'chart-plans--dismissed-on-four-hours',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: 'chart',
  },
  // A triangle thrust, whose entry moves along a line.
  { story: 'plans-details--thrust', viewports: DESKTOP, themes: THEMES, ready: details },
  { story: 'plans-details--thrust', viewports: ['phone'], themes: ['dark'], ready: details },
  { story: 'plans-details--thrust-armed', viewports: DESKTOP, themes: ['dark'], ready: details },
  { story: 'plans-risk-ruler--moving', viewports: DESKTOP, themes: THEMES, ready: ruler },
  { story: 'plans-drawer--thrust', viewports: DESKTOP, themes: ['dark'], ready: drawer },
  { story: 'chart-plans--thrust', viewports: DESKTOP, themes: THEMES, ready: 'chart' },
  { story: 'chart-plans--thrust', viewports: ['phone'], themes: ['dark'], ready: 'chart' },
  {
    story: 'chart-plans--thrust',
    viewports: DESKTOP,
    themes: ['dark'],
    palette: 'colorblind',
    ready: 'chart',
  },
  { story: 'chart-plans--thrust-spot', viewports: DESKTOP, themes: ['dark'], ready: 'chart' },
  { story: 'chart-plans--thrust-short', viewports: DESKTOP, themes: ['light'], ready: 'chart' },
  { story: 'chart-plans--thrust-armed', viewports: DESKTOP, themes: ['dark'], ready: 'chart' },
  // A connected Bybit account: the position box, its warnings and the portfolio banner.
  {
    story: 'plans-details--taken-with-position',
    viewports: DESKTOP,
    themes: THEMES,
    ready: details,
    fullPage: true,
  },
  {
    story: 'plans-details--taken-with-position',
    viewports: ['phone'],
    themes: ['dark'],
    ready: details,
    fullPage: true,
  },
  {
    story: 'plans-details--position-warnings',
    viewports: DESKTOP,
    themes: THEMES,
    ready: details,
    fullPage: true,
  },
  {
    story: 'plans-details--position-warnings',
    viewports: ['phone'],
    themes: ['dark'],
    ready: details,
    fullPage: true,
  },
  {
    story: 'plans-details--old-position',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: details,
    fullPage: true,
  },
  { story: 'plans-screen--unlimited', viewports: DESKTOP, themes: ['dark'], ready: screen },
  { story: 'plans-screen--no-bybit-equity', viewports: DESKTOP, themes: ['dark'], ready: screen },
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

test('the ? of a label on two lines stands behind its last word', async ({ page }) => {
  await page.setViewportSize(VIEWPORTS.desktop)
  await openStory(page, 'plans-details--taken-with-position')
  const what = page.getByRole('button', { name: 'What is Plan entry, limit order?' })
  await what.waitFor()
  const found = await what.evaluate((button) => {
    const range = document.createRange()
    range.selectNodeContents(button.previousElementSibling!)
    const lines = [...range.getClientRects()]
    const last = lines.at(-1)!
    const icon = button.getBoundingClientRect()
    return {
      lines: new Set(lines.map((line) => Math.round(line.top))).size,
      gap: icon.left - last.right,
      off: Math.abs((icon.top + icon.bottom) / 2 - (last.top + last.bottom) / 2),
    }
  })
  expect(found.lines).toBe(2)
  expect(found.gap).toBeGreaterThanOrEqual(0)
  expect(found.gap).toBeLessThanOrEqual(6)
  expect(found.off).toBeLessThanOrEqual(2)
})
