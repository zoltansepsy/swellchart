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

const BOTH: ViewportName[] = ['phone', 'desktop']
const DESKTOP: ViewportName[] = ['desktop']
const THEMES: Theme[] = ['dark', 'light']

/** The dialog, with the text its story ends on. */
const dialog =
  (text: string | RegExp) =>
  async (page: Page): Promise<void> => {
    await page.getByRole('dialog').getByText(text).first().waitFor()
  }
const rows = async (page: Page) => {
  await page
    .getByRole('button', { name: /^Review:/ })
    .first()
    .waitFor()
}
/** The inspector is taller than the window: the box and the journal under it are further down. */
const box = async (page: Page) => {
  const review = page.getByRole('button', { name: /^Review:/ })
  await review.waitFor()
  await review.evaluate((node) => node.scrollIntoView({ block: 'center' }))
}
const tray = async (page: Page) => {
  await page.getByRole('link', { name: /on the Plans screen/ }).waitFor()
}

const SHOTS: Shot[] = [
  {
    story: 'matches-dialog--proposed',
    viewports: BOTH,
    themes: THEMES,
    ready: dialog(/#101 Long/),
  },
  {
    story: 'matches-dialog--proposed',
    viewports: DESKTOP,
    themes: ['dark'],
    palette: 'colorblind',
    ready: dialog(/#101 Long/),
  },
  { story: 'matches-dialog--closed', viewports: BOTH, themes: THEMES, ready: dialog(/#103 Long/) },
  {
    story: 'matches-dialog--two-orders',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: dialog(/#101 Long/),
  },
  {
    story: 'matches-dialog--more-fills',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: dialog(/#103 Long/),
  },
  {
    story: 'matches-dialog--confirmed',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: dialog(/#104 Long/),
  },
  {
    story: 'matches-dialog--plan-with-its-own-match',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: dialog('Already with plan #104'),
  },
  {
    story: 'matches-dialog--none-of-my-plans',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: dialog(/loses this match/),
  },
  {
    story: 'matches-dialog--new-fill',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: dialog(/has arrived/),
  },
  {
    story: 'matches-dialog--refused',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: dialog(/older than the plan/),
  },
  {
    story: 'matches-dialog--saved',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: dialog(/is now taken/),
  },
  { story: 'plans-screen--to-confirm', viewports: BOTH, themes: THEMES, ready: rows },
  { story: 'live-notificationtray--to-confirm', viewports: BOTH, themes: THEMES, ready: tray },
  { story: 'plans-details--matched', viewports: DESKTOP, themes: ['dark'], ready: box },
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

test('the tray with trades fits a short screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 664 })
  await openStory(page, 'live-notificationtray--to-confirm-long')
  await tray(page)
  const popover = page.getByRole('dialog')
  const last = popover.getByRole('listitem').last()
  await last.scrollIntoViewIfNeeded()
  await expect(last).toBeInViewport({ ratio: 1 })
  const box = (await popover.boundingBox())!
  expect(box.y + box.height).toBeLessThanOrEqual(664)
})
