import { expect, test } from '@playwright/test'

import { openStory, settle, VIEWPORTS } from './helpers.ts'

type Probe = {
  __scenarioProbe?: (id: string) => { x: number; y: number } | null
  __scenarioIds?: string[]
  __axisLeft?: () => number
}

/**
 * Pointer interaction with the counts on the real chart: hover a ghosted count and click it.
 * (The story has no inspector; the picker's checked chip and the card are what the click changes.)
 */
test('hovering a ghost shows its card and clicking it highlights that count', async ({ page }) => {
  await page.setViewportSize(VIEWPORTS.desktop)
  await openStory(page, 'chart-scenarios--default')
  await settle(page)
  await page.waitForFunction(() => (window as unknown as Probe).__scenarioProbe !== undefined)

  const rank4 = page.getByRole('radio', { name: /^Count 4,/ })
  await expect(page.getByRole('radio', { name: /^Count 1,/ })).toBeChecked()
  await expect(rank4).not.toBeChecked()

  // The ids come from the story (a chip's accessible name has none).
  const id = await page.evaluate(() => {
    return (window as unknown as Probe).__scenarioIds?.[3] ?? null
  })
  expect(id).not.toBeNull()
  const at = await page.evaluate((x) => (window as unknown as Probe).__scenarioProbe!(x), id!)
  expect(at).not.toBeNull()

  await page.mouse.move(at!.x, at!.y)
  const card = page.locator('[aria-hidden="true"].pointer-events-none.z-20')
  await expect(card).toContainText(/^4 · .* click to inspect$/)

  await page.mouse.click(at!.x, at!.y)
  await expect(rank4).toBeChecked()
  await expect(page.getByRole('radio', { name: /^Count 1,/ })).not.toBeChecked()
})

// On a phone the picker must stay left of the price axis, with the first layout and without any
// crosshair or tick to correct it: the T1 and Inv axis tags have to stay readable.
for (const story of ['chart-scenarios--default', 'chart-scenarios--candidate-highlighted'])
  test(`${story}: the legend and the picker end left of the price axis at 390 px`, async ({
    page,
  }) => {
    await page.setViewportSize(VIEWPORTS.phone)
    await openStory(page, story)
    await settle(page)
    await page.waitForFunction(() => (window as unknown as Probe).__axisLeft !== undefined)
    const axisLeft = await page.evaluate(() => (window as unknown as Probe).__axisLeft!())
    const right = async (locator: ReturnType<typeof page.locator>) =>
      locator.evaluate((el) => el.getBoundingClientRect().right)
    const legend = await right(page.getByTestId('chart-legend'))
    const group = await right(page.getByRole('radiogroup', { name: 'Wave counts' }))
    const info = await right(page.getByRole('button', { name: 'About the bars, and Whole count' }))
    console.log(
      `PHONE_LAYOUT ${story} axisLeft=${axisLeft} legend=${legend} chips=${group} info=${info}`,
    )
    expect(axisLeft).toBeLessThan(VIEWPORTS.phone.width)
    expect(legend).toBeLessThanOrEqual(axisLeft)
    expect(group).toBeLessThanOrEqual(axisLeft)
    expect(info).toBeLessThanOrEqual(axisLeft)
  })
