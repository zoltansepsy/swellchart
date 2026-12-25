import { expect, test } from '@playwright/test'

import { openStory, settle, shotName, VIEWPORTS, type Theme, type ViewportName } from './helpers.ts'

const THEMES: Theme[] = ['dark', 'light']
const SHOTS: { story: string; viewport: ViewportName; card?: boolean }[] = [
  { story: 'chart-news-marks--fifteen-minutes', viewport: 'desktop' },
  { story: 'chart-news-marks--hourly', viewport: 'desktop' },
  { story: 'chart-news-marks--daily', viewport: 'desktop' },
  { story: 'chart-news-marks--phone', viewport: 'phone' },
  // The card, opened as the keyboard does.
  { story: 'chart-news-marks--hourly', viewport: 'desktop', card: true },
  { story: 'chart-news-marks--phone', viewport: 'phone', card: true },
]

for (const { story, viewport, card } of SHOTS) {
  for (const theme of THEMES) {
    const name = card ? `${story}-card` : story
    test(`${name} at ${viewport}, ${theme}`, async ({ page }) => {
      await page.setViewportSize(VIEWPORTS[viewport])
      await openStory(page, story, { theme })
      await settle(page)
      if (card) {
        await page.getByRole('button', { name: 'News headlines in view' }).focus()
        await page.keyboard.press('Enter')
        await page.getByRole('dialog', { name: 'News headlines' }).waitFor()
      }
      await expect(page).toHaveScreenshot(shotName(name, viewport, theme))
    })
  }
}
