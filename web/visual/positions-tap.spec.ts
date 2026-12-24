import { expect, test } from '@playwright/test'

import { openStory, settle, VIEWPORTS } from './helpers.ts'

/**
 * A real tap: the chart library looks for what is under the pointer only when the crosshair moves,
 * and a tap moves none, so no unit test can show that a finger reaches a line.
 */
test.use({ viewport: VIEWPORTS.phone, hasTouch: true, isMobile: true })

/** Where the story's lines are at this size: see the screenshot of the same story on a phone. */
const Y = { takeProfit: 299, stop: 488, nothing: 360 }

test('a tap near a position line opens its card, and a tap elsewhere closes it', async ({
  page,
}) => {
  await openStory(page, 'chart-positions--with-plan')
  await settle(page)
  const card = page.getByTestId('position-card')
  // Not on the line: a finger is given more room than a pointer.
  await page.touchscreen.tap(60, Y.takeProfit + 10)
  await expect(card).toContainText('Bybit position · Take-profit')
  await page.waitForTimeout(600) // apart from a double tap
  await page.touchscreen.tap(60, Y.stop)
  await expect(card).toContainText('Bybit position · Stop')
  await expect(card).toContainText('USDT if it is hit')
  await page.waitForTimeout(600)
  await page.touchscreen.tap(60, Y.nothing)
  await expect(card).toHaveCount(0)
})

test('after a long press on a line, taps still go by where they are', async ({ page }) => {
  await openStory(page, 'chart-positions--with-plan')
  await settle(page)
  const card = page.getByTestId('position-card')
  // Playwright's touchscreen only taps: the hold goes through the protocol.
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('Input.dispatchTouchEvent', {
    type: 'touchStart',
    touchPoints: [{ x: 60, y: Y.stop }],
  })
  await page.waitForTimeout(900)
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
  const tap = async (y: number) => {
    await page.waitForTimeout(600)
    await page.touchscreen.tap(60, y)
  }
  await tap(Y.nothing)
  await expect(card).toHaveCount(0)
  await tap(Y.nothing)
  await expect(card).toHaveCount(0)
  await tap(Y.takeProfit)
  await expect(card).toContainText('Bybit position · Take-profit')
  await tap(Y.nothing)
  await expect(card).toHaveCount(0)
})
