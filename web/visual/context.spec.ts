import { expect, test, type Page } from '@playwright/test'

import { openStory, settle, shotName, VIEWPORTS, type Theme, type ViewportName } from './helpers.ts'

interface Shot {
  story: string
  viewport: ViewportName
  ready: 'chart' | ((page: Page) => Promise<void>)
}

const THEMES: Theme[] = ['dark', 'light']

const card = async (page: Page) => {
  await page.locator('#storybook-root section').waitFor()
}
const text = (pattern: RegExp) => async (page: Page) => {
  await page.locator('#storybook-root').getByText(pattern).waitFor()
}

const SHOTS: Shot[] = [
  { story: 'context-card--default', viewport: 'phone', ready: card },
  { story: 'context-card--crowded-and-tense', viewport: 'phone', ready: card },
  { story: 'context-card--no-history', viewport: 'phone', ready: card },
  { story: 'context-card--refused', viewport: 'phone', ready: card },
  { story: 'context-card--due-soon', viewport: 'phone', ready: card },
  { story: 'context-card--out-of-date', viewport: 'phone', ready: card },
  { story: 'context-card--never-read', viewport: 'phone', ready: card },
  { story: 'context-card--loading', viewport: 'phone', ready: card },
  { story: 'context-card--failed', viewport: 'phone', ready: text(/calendar is not available/) },
  { story: 'context-card--warning', viewport: 'phone', ready: text(/moves are larger/) },
  { story: 'chart-releases--hourly', viewport: 'desktop', ready: 'chart' },
  { story: 'chart-releases--daily', viewport: 'desktop', ready: 'chart' },
  { story: 'chart-releases--phone', viewport: 'phone', ready: 'chart' },
  { story: 'chart-releases--phone-with-readings', viewport: 'phone', ready: 'chart' },
]

for (const { story, viewport, ready } of SHOTS) {
  for (const theme of THEMES) {
    test(`${story} at ${viewport}, ${theme}`, async ({ page }) => {
      await page.setViewportSize(VIEWPORTS[viewport])
      await openStory(page, story, { theme })
      if (ready === 'chart') await settle(page)
      else await ready(page)
      await expect(page).toHaveScreenshot(shotName(story, viewport, theme))
    })
  }
}
