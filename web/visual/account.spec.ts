import { expect, test, type Page } from '@playwright/test'

import { openStory, shotName, VIEWPORTS, type Theme, type ViewportName } from './helpers.ts'

interface Shot {
  story: string
  themes: Theme[]
  /** What to wait for before the shot. */
  ready: (page: Page) => Promise<void>
}

const BOTH: ViewportName[] = ['phone', 'desktop']
const DARK: Theme[] = ['dark']
const THEMES: Theme[] = ['dark', 'light']

const title = (page: Page) =>
  page.getByRole('heading', { level: 1, name: 'Bybit account' }).waitFor()
const figures = async (page: Page) => {
  await title(page)
  await page.getByRole('table').waitFor()
}
const text = (words: string | RegExp) => async (page: Page) => {
  await title(page)
  await page.getByText(words).first().waitFor()
}

const SHOTS: Shot[] = [
  { story: 'account-screen--connected', themes: THEMES, ready: figures },
  { story: 'account-screen--waiting', themes: DARK, ready: text(/after the first full sync/) },
  { story: 'account-screen--stopped', themes: DARK, ready: figures },
  { story: 'account-screen--cross-margin', themes: DARK, ready: figures },
  { story: 'account-screen--not-connected', themes: DARK, ready: text('Connect in Settings') },
]

for (const { story, themes, ready } of SHOTS) {
  for (const viewport of BOTH) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}`, async ({ page }) => {
        // The screen scrolls inside itself, so a tall window shows the whole of it.
        const { width } = VIEWPORTS[viewport]
        await page.setViewportSize({ width, height: viewport === 'phone' ? 2000 : 1500 })
        await openStory(page, story, { theme })
        await ready(page)
        // Nothing scrolls sideways, the fills table included.
        const overflows = await page.evaluate(() =>
          [...document.querySelectorAll('[data-slot="table-container"]')].some(
            (el) => el.scrollWidth > el.clientWidth,
          ),
        )
        expect(overflows).toBe(false)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme))
      })
    }
  }
}
