import { expect, test, type Page } from '@playwright/test'

import { openStory, shotName, VIEWPORTS, type Theme, type ViewportName } from './helpers.ts'

const STORIES = ['up', 'half', 'flat', 'stale', 'not-ready', 'open'] as const
const SIZES: ViewportName[] = ['phone', 'desktop']
const THEMES: Theme[] = ['dark', 'light']

const badge = (page: Page) => page.getByRole('button', { name: /Trend filter/ })

for (const name of STORIES) {
  const story = `trend-filter-badge--${name}`
  for (const viewport of SIZES) {
    for (const theme of THEMES) {
      test(`${story} at ${viewport}, ${theme}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme })
        await badge(page).waitFor()
        if (name === 'open') {
          await badge(page).click()
          await page.getByText('It does not change your wave counts, plans or sizes.').waitFor()
          await page.mouse.move(0, 0)
        }
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme))
      })
    }
  }
}
