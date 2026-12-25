import { expect, test, type Page } from '@playwright/test'

import { openStory, settle, shotName, VIEWPORTS, type Theme, type ViewportName } from './helpers.ts'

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

// The strip under the price.
for (const name of ['daily', 'weekly', 'daily-with-releases'] as const) {
  const story = `chart-trend-filter--${name}`
  for (const viewport of SIZES) {
    for (const theme of THEMES) {
      test(`${story} at ${viewport}, ${theme}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme })
        await settle(page)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme))
      })
    }
  }
}

for (const theme of THEMES) {
  test(`chart-trend-filter--daily at desktop, ${theme}, colour-blind palette`, async ({ page }) => {
    const story = 'chart-trend-filter--daily'
    await page.setViewportSize(VIEWPORTS.desktop)
    await openStory(page, story, { theme, palette: 'colorblind' })
    await settle(page)
    await expect(page).toHaveScreenshot(shotName(story, 'desktop', theme, 'colorblind'))
  })
}

// The line on a long plan made while the filter was flat, and the size limit by its size.
for (const viewport of SIZES) {
  for (const theme of THEMES) {
    const story = 'plans-details--against-trend-filter'
    test(`${story} at ${viewport}, ${theme}`, async ({ page }) => {
      await page.setViewportSize(VIEWPORTS[viewport])
      await openStory(page, story, { theme })
      await page.getByText('Against the trend filter:').waitFor()
      await expect(page).toHaveScreenshot(shotName(story, viewport, theme), { fullPage: true })
    })
  }
}
