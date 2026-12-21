import { expect, test } from '@playwright/test'

import { openStory, shotName, VIEWPORTS, type Theme, type ViewportName } from './helpers.ts'

const SHELL: { story: string; viewport: ViewportName; themes: Theme[] }[] = [
  { story: 'shell-layout--desktop', viewport: 'desktop', themes: ['dark', 'light'] },
  { story: 'shell-layout--desktop-panels-open', viewport: 'desktop', themes: ['dark'] },
  { story: 'shell-layout--tablet', viewport: 'tablet', themes: ['dark'] },
  { story: 'shell-layout--phone', viewport: 'phone', themes: ['dark', 'light'] },
  { story: 'shell-layout--phone-detail-sheet', viewport: 'phone', themes: ['dark'] },
]

for (const { story, viewport, themes } of SHELL) {
  for (const theme of themes) {
    test(`${story} at ${viewport}, ${theme}`, async ({ page }) => {
      await page.setViewportSize(VIEWPORTS[viewport])
      await openStory(page, story, { theme })
      if (story.includes('sheet')) await page.getByRole('dialog').waitFor()
      await expect(page).toHaveScreenshot(shotName(story, viewport, theme))
    })
  }
}
