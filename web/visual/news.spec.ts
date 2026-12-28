import { expect, test, type Page } from '@playwright/test'

import { openStory, shotName, VIEWPORTS, type Theme, type ViewportName } from './helpers.ts'

interface Shot {
  story: string
  viewports: ViewportName[]
  themes: Theme[]
}

const BOTH: ViewportName[] = ['phone', 'desktop']
const DESKTOP: ViewportName[] = ['desktop']
const THEMES: Theme[] = ['dark', 'light']

const ready = async (page: Page) => {
  await page
    .locator('#storybook-root')
    .locator('li, [role="status"]:not(.sr-only), [role="alert"], h2')
    .first()
    .waitFor()
}

const SHOTS: Shot[] = [
  { story: 'news-screen--default', viewports: BOTH, themes: THEMES },
  { story: 'news-screen--panel', viewports: DESKTOP, themes: THEMES },
  { story: 'news-screen--loading', viewports: DESKTOP, themes: ['dark'] },
  { story: 'news-screen--empty', viewports: BOTH, themes: ['dark'] },
  { story: 'news-screen--filtered-empty', viewports: DESKTOP, themes: ['dark'] },
  { story: 'news-screen--failed', viewports: DESKTOP, themes: ['dark'] },
  { story: 'news-screen--sources-in-trouble', viewports: BOTH, themes: ['dark'] },
  { story: 'news-screen--long-titles', viewports: BOTH, themes: ['dark'] },
  { story: 'news-screen--expanded', viewports: BOTH, themes: ['dark'] },
  { story: 'news-screen--posts', viewports: BOTH, themes: THEMES },
  { story: 'news-screen--fast-news-lost', viewports: BOTH, themes: ['dark'] },
  { story: 'news-screen--posts-only-empty', viewports: ['phone'], themes: ['dark'] },
  { story: 'news-screen--moves-list', viewports: BOTH, themes: ['dark'] },
  { story: 'news-screen--move-opened', viewports: BOTH, themes: THEMES },
  { story: 'news-screen--move-without-headline', viewports: ['phone'], themes: ['dark'] },
  { story: 'news-screen--moves-fast-news-lost', viewports: ['phone'], themes: ['dark'] },
  { story: 'news-screen--moves-many-in-a-day', viewports: ['phone'], themes: ['dark'] },
  { story: 'news-screen--moves-none-today', viewports: BOTH, themes: ['dark'] },
  { story: 'news-screen--move-gone', viewports: ['phone'], themes: ['dark'] },
]

for (const { story, viewports, themes } of SHOTS) {
  for (const viewport of viewports) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme })
        await ready(page)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme))
      })
    }
  }
}
