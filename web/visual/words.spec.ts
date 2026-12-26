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

test('a card goes out of sight with its ?', async ({ page }) => {
  await openStory(page, 'words-hint--in-a-scrolling-pane')
  await page.getByRole('button', { name: 'What is Invalid below?' }).click()
  const card = page.getByRole('dialog')
  await expect(card).toBeVisible()
  await page.getByTestId('pane').evaluate((pane) => pane.scrollTo(0, pane.scrollHeight))
  await expect(card).toBeHidden()
})

test.describe('a phone sheet of a hint in a row', () => {
  test.use({ hasTouch: true, viewport: VIEWPORTS.phone })
  for (const way of ['the ×', 'the dimmed page']) {
    test(`closes with ${way} and never presses the row`, async ({ page }) => {
      await openStory(page, 'words-hint--in-a-pressable-row')
      await page.getByRole('button', { name: 'What is Invalid below?' }).tap()
      const sheet = page.getByRole('dialog')
      await expect(sheet).toBeVisible()
      if (way === 'the ×') await sheet.getByRole('button', { name: 'Close' }).tap()
      else await page.touchscreen.tap(195, 100)
      await expect(sheet).toBeHidden()
      await expect(page.getByTestId('presses')).toHaveText('Row pressed 0 times')
    })
  }
})
