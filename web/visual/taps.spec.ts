import { expect, test, type Page } from '@playwright/test'

import { openStory, settle, VIEWPORTS } from './helpers.ts'

/**
 * Real taps on the chart's overlays (the library looks for what is under the pointer only when the
 * crosshair moves, and a tap moves none, so no unit test can show that a finger reaches a shape).
 */
test.use({ viewport: VIEWPORTS.phone, hasTouch: true, isMobile: true })

/** The stories' probe (ChartTaps.stories.tsx). */
declare global {
  interface Window {
    __pointAt?: (time: number, price: number) => { x: number; y: number } | null
    __paneCentre?: (pane: number) => { x: number; y: number }
    __tapData?: Record<string, { time: number; price: number; above?: boolean; opens?: string }>
  }
}

async function open(page: Page, story: string) {
  await openStory(page, `chart-taps--${story}`)
  await settle(page)
  await page.waitForFunction(() => window.__pointAt !== undefined)
}

/** Where a named shape of the story is now: the chart scrolls to what is selected. */
async function at(page: Page, name: string) {
  await settle(page)
  const point = await page.evaluate((n) => {
    const target = window.__tapData![n]!
    const p = window.__pointAt!(target.time, target.price)
    // A wave's label sits 6 px off the wave's end, and is 18 px high.
    const off = target.above === undefined ? 0 : target.above ? -15 : 15
    return p && { x: p.x, y: p.y + off }
  }, name)
  expect(point).not.toBeNull()
  const { width, height } = VIEWPORTS.phone
  expect(point!.x).toBeGreaterThan(0)
  expect(point!.x).toBeLessThan(width)
  expect(point!.y).toBeGreaterThan(0)
  expect(point!.y).toBeLessThan(height)
  return point!
}

/** Apart from the tap before, which the two would otherwise be a double tap with. */
async function tap(page: Page, { x, y }: { x: number; y: number }) {
  await page.waitForTimeout(600)
  await page.touchscreen.tap(x, y)
}

/**
 * On a phone a tap shows the card first; its "Details" opens them. By a finger too: a click would
 * leave a mouse resting on whatever was under the card.
 */
async function details(page: Page) {
  await page.getByTestId('chart-hint').getByRole('button', { name: 'Details' }).tap()
}

/** Playwright's touchscreen only taps: a hold, a drag and a pinch go through the protocol. */
async function fingers(page: Page) {
  const cdp = await page.context().newCDPSession(page)
  return (type: 'touchStart' | 'touchMove' | 'touchEnd', ...touchPoints: object[]) =>
    cdp.send('Input.dispatchTouchEvent', {
      type,
      touchPoints: touchPoints as { x: number; y: number }[],
    })
}

test("a tap near a plan's line or a gap's band opens its details", async ({ page }) => {
  await open(page, 'plan-and-gap')
  const opened = page.getByTestId('opened')
  const entry = await at(page, 'entry')
  await tap(page, await at(page, 'empty'))
  await expect(opened).toHaveText('closed')
  // Not on the line: a finger is given more room than a pointer.
  await tap(page, { x: entry.x, y: entry.y + 10 })
  await details(page)
  await expect(opened).toHaveText('plan:101')
  await opened.click()
  await expect(opened).toHaveText('closed')
  await tap(page, await at(page, 'gap'))
  await details(page)
  await expect(opened).toHaveText('gap:7')
})

test('a tap on a wave label selects its count', async ({ page }) => {
  await open(page, 'waves')
  const opened = page.getByTestId('opened')
  const opens = await page.evaluate(() => window.__tapData!.label!.opens!)
  await tap(page, await at(page, 'label'))
  await details(page)
  await expect(opened).toHaveText(opens)
})

test('of two shapes under a finger one reacts, and it takes the card of the other', async ({
  page,
}) => {
  await open(page, 'stacked')
  const opened = page.getByTestId('opened')
  const card = page.getByTestId('chart-hint')
  // The position's stop lies on the plan's: the position is first.
  await tap(page, await at(page, 'stop'))
  await expect(card).toContainText('Bybit position · Stop')
  await expect(opened).toHaveText('closed')
  // The card lies over what is above the stop.
  await card.getByRole('button', { name: 'Close' }).tap()
  // The plan's entry line over a gap band: the line is first.
  await tap(page, await at(page, 'entry'))
  await details(page)
  await expect(opened).toHaveText('plan:101')
  await expect(card).toHaveCount(0)
  await opened.click()
  const stop = await at(page, 'stop')
  await tap(page, stop)
  await expect(card).toBeVisible()
  await tap(page, await at(page, 'empty'))
  await expect(card).toHaveCount(0)
  await expect(opened).toHaveText('closed')
})

test('after a long press on a shape, taps still go by where they are', async ({ page }) => {
  await open(page, 'plan-and-gap')
  const opened = page.getByTestId('opened')
  const entry = await at(page, 'entry')
  const touch = await fingers(page)
  await touch('touchStart', entry)
  await page.waitForTimeout(900)
  await touch('touchEnd')
  await tap(page, await at(page, 'empty'))
  await tap(page, await at(page, 'empty'))
  await expect(opened).toHaveText('closed')
  await tap(page, await at(page, 'gap'))
  await details(page)
  await expect(opened).toHaveText('gap:7')
})

test('the tap that removes a long press’s crosshair opens nothing', async ({ page }) => {
  await open(page, 'plan-and-gap')
  const opened = page.getByTestId('opened')
  const touch = await fingers(page)
  await touch('touchStart', await at(page, 'empty'))
  await page.waitForTimeout(900)
  await touch('touchEnd')
  const gap = await at(page, 'gap')
  await tap(page, gap)
  await expect(opened).toHaveText('closed')
  await tap(page, gap)
  await details(page)
  await expect(opened).toHaveText('gap:7')
})

test('after a long press on the volume pane, the first tap on a line opens it', async ({
  page,
}) => {
  await open(page, 'plan-and-gap')
  const opened = page.getByTestId('opened')
  const entry = await at(page, 'entry')
  const touch = await fingers(page)
  await touch('touchStart', await page.evaluate(() => window.__paneCentre!(1)))
  await page.waitForTimeout(900)
  await touch('touchEnd')
  // The crosshair stays up: the library removes it only for a tap in the pane of the long press.
  await tap(page, entry)
  await details(page)
  await expect(opened).toHaveText('plan:101')
})

test('a finger reaches a shape while a resting mouse shows a crosshair', async ({ page }) => {
  await open(page, 'plan-and-gap')
  const opened = page.getByTestId('opened')
  const empty = await at(page, 'empty')
  const entry = await at(page, 'entry')
  await page.mouse.move(empty.x, empty.y)
  await tap(page, entry)
  await details(page)
  await expect(opened).toHaveText('plan:101')
})

test('a drag or a pinch opens nothing', async ({ page }) => {
  await open(page, 'plan-and-gap')
  const opened = page.getByTestId('opened')
  const touch = await fingers(page)
  const entry = await at(page, 'entry')
  await touch('touchStart', entry)
  for (let step = 1; step <= 8; step++) {
    await touch('touchMove', { x: entry.x - 5 * step, y: entry.y })
  }
  await touch('touchEnd')
  await page.waitForTimeout(600)
  const gap = await at(page, 'gap')
  const other = { x: gap.x - 80, y: gap.y }
  await touch('touchStart', { ...gap, id: 1 }, { ...other, id: 2 })
  for (let step = 1; step <= 8; step++) {
    await touch(
      'touchMove',
      { x: gap.x + 3 * step, y: gap.y, id: 1 },
      { x: other.x - 3 * step, y: gap.y, id: 2 },
    )
  }
  await touch('touchEnd')
  await expect(opened).toHaveText('closed')
  // And a tap still reaches: the view has moved, the shapes with it.
  await tap(page, await at(page, 'gap'))
  await details(page)
  await expect(opened).toHaveText('gap:7')
})

test('the tabs of the News screen are tall enough for a finger', async ({ page }) => {
  await openStory(page, 'news-screen--default')
  for (const name of [/^Headlines$/, /^Sudden moves/]) {
    const box = await page.getByRole('tab', { name }).boundingBox()
    expect(box!.height).toBeGreaterThanOrEqual(40)
  }
})
