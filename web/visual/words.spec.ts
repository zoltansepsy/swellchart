import { expect, test } from '@playwright/test'

import { openStory, shotName, VIEWPORTS, type Theme, type ViewportName } from './helpers.ts'

const SHOTS: [ViewportName, Theme][] = [
  ['desktop', 'dark'],
  ['desktop', 'light'],
  ['phone', 'dark'],
  ['phone', 'light'],
]

for (const [viewport, theme] of SHOTS) {
  test(`a card of facts with a hint open at ${viewport}, ${theme}`, async ({ page }) => {
    await page.setViewportSize(VIEWPORTS[viewport])
    await openStory(page, 'words-fact--card', { theme })
    await page.getByRole('button', { name: 'What is Stop?' }).click()
    // The long texts are a file of their own: wait for them.
    await page.getByRole('dialog').getByText('The price at which').waitFor()
    await expect(page).toHaveScreenshot(shotName('words-hint', viewport, theme), {
      animations: 'disabled',
    })
  })
}
