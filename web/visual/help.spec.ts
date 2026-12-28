import { expect, test } from '@playwright/test'

import { openStory, shotName, VIEWPORTS, type Theme, type ViewportName } from './helpers.ts'

const SHOTS: { story: string; themes: Theme[]; ready: string }[] = [
  { story: 'help-panel--start', themes: ['dark', 'light'], ready: 'All words' },
  { story: 'help-panel--word', themes: ['dark'], ready: 'Related words' },
  { story: 'help-panel--search', themes: ['dark'], ready: 'Your liquidation' },
]
const SIZES: ViewportName[] = ['phone', 'desktop']

for (const { story, themes, ready } of SHOTS) {
  for (const viewport of SIZES) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme })
        await page.getByText(ready, { exact: true }).waitFor()
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme))
      })
    }
  }
}
