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
  const card = page.getByTestId('chart-hint')
  await expect(card).toContainText(/^Count 4 · .*click to inspect/)

  await page.mouse.click(at!.x, at!.y)
  await expect(rank4).toBeChecked()
  await expect(page.getByRole('radio', { name: /^Count 1,/ })).not.toBeChecked()
})
