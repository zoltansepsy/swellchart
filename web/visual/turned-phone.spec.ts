import { expect, test } from '@playwright/test'

import { openStory, VIEWPORTS } from './helpers.ts'

// Touch is what makes `pointer: coarse` match, which tells a phone from a small window.
test.use({ viewport: VIEWPORTS.phone, hasTouch: true, isMobile: true })

test('a turned phone keeps a half-written journal entry', async ({ page }) => {
  await openStory(page, 'shell-turned-phone--plans')
  const tabs = page.getByRole('navigation', { name: 'Tabs' })
  const form = page.getByRole('form', { name: 'Log the exit' })
  await page.getByRole('radio', { name: 'Taken' }).tap()
  await page.getByRole('button', { name: 'Log the exit' }).tap()
  await form.getByLabel('Price you sold at, on the perpetual').fill('101350,5')
  await form.getByLabel('Notes').fill('half written')

  await page.setViewportSize({ width: 844, height: 390 })
  // The full-screen chart: no bars, and the form is really gone.
  await expect(tabs).toHaveCount(0)
  await expect(form).toHaveCount(0)

  await page.setViewportSize(VIEWPORTS.phone)
  await expect(tabs).toBeVisible()
  await expect(page.getByRole('radio', { name: 'Taken' })).toBeChecked()
  await expect(form.getByLabel('Price you sold at, on the perpetual')).toHaveValue('101350,5')
  await expect(form.getByLabel('Notes')).toHaveValue('half written')
  const stored = await page.evaluate(() =>
    JSON.stringify([{ ...localStorage }, { ...sessionStorage }]),
  )
  expect(stored).not.toContain('half written')
})
