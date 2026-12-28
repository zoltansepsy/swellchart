import { expect, test } from '@playwright/test'

import {
  openStory,
  settle,
  shotName,
  VIEWPORTS,
  type Palette,
  type Theme,
  type ViewportName,
} from './helpers.ts'

interface Shot {
  story: string
  viewports: ViewportName[]
  themes: Theme[]
  palette?: Palette
  /** The loading state never finishes drawing, so it has nothing to wait for. */
  noReady?: boolean
}

const BOTH: ViewportName[] = ['phone', 'desktop']
const DESKTOP: ViewportName[] = ['desktop']
const THEMES: Theme[] = ['dark', 'light']

const SHOTS: Shot[] = [
  { story: 'chart-chartview--default', viewports: BOTH, themes: THEMES },
  { story: 'chart-chartview--all-panes', viewports: BOTH, themes: ['dark'] },
  { story: 'chart-chartview--all-panes', viewports: DESKTOP, themes: ['light'] },
  { story: 'chart-chartview--with-overlays', viewports: DESKTOP, themes: THEMES },
  { story: 'chart-chartview--closed-bars-only', viewports: DESKTOP, themes: ['dark'] },
  { story: 'chart-chartview--spike-bar', viewports: DESKTOP, themes: ['dark'] },
  {
    story: 'chart-chartview--default',
    viewports: DESKTOP,
    themes: ['dark'],
    palette: 'colorblind',
  },
  { story: 'chart-chartview--loading', viewports: BOTH, themes: ['dark'], noReady: true },
  { story: 'chart-chartview--empty', viewports: BOTH, themes: ['dark'] },
  { story: 'chart-chartview--error', viewports: BOTH, themes: ['dark'] },
  { story: 'chart-chartview--loading-older', viewports: DESKTOP, themes: ['dark'] },
  { story: 'chart-chartview--older-error', viewports: DESKTOP, themes: ['dark'] },
  { story: 'chart-label-layer--crowded', viewports: BOTH, themes: ['dark'] },
  { story: 'chart-label-layer--crowded', viewports: DESKTOP, themes: ['light'] },
  {
    story: 'chart-label-layer--crowded',
    viewports: DESKTOP,
    themes: ['dark'],
    palette: 'colorblind',
  },
  { story: 'chart-label-layer--phone', viewports: ['phone'], themes: ['dark'] },
  { story: 'chart-label-layer--low-pane', viewports: BOTH, themes: ['dark'] },
  { story: 'chart-label-layer--far-levels', viewports: DESKTOP, themes: ['dark'] },
  { story: 'chart-label-layer--tiny-prices', viewports: DESKTOP, themes: ['dark'] },
  { story: 'chart-label-layer--huge-prices', viewports: BOTH, themes: ['dark'] },
  { story: 'chart-label-layer--two-positions', viewports: BOTH, themes: ['dark'] },
  { story: 'chart-label-layer--two-positions-phone', viewports: ['phone'], themes: ['dark'] },
  { story: 'chart-phone--crowded', viewports: ['phone'], themes: THEMES },
  { story: 'chart-phone--candles-failed', viewports: ['phone'], themes: ['dark'] },
  { story: 'chart-phone--no-candles', viewports: ['phone'], themes: ['dark'] },
  { story: 'chart-phone--no-new-price', viewports: ['phone'], themes: ['dark'] },
  { story: 'chart-phone--arrives-late', viewports: ['phone'], themes: ['dark'] },
  { story: 'chart-phone--connection-lost', viewports: ['phone'], themes: ['dark'] },
  { story: 'chart-phone--no-counts-on-length', viewports: ['phone'], themes: ['dark'] },
  { story: 'chart-phone--market-without-counts', viewports: ['phone'], themes: ['dark'] },
  { story: 'chart-phone--counts-switched-off', viewports: ['phone'], themes: ['dark'] },
  { story: 'chart-phone--loading', viewports: ['phone'], themes: ['dark'], noReady: true },
]

for (const { story, viewports, themes, palette = 'standard', noReady } of SHOTS) {
  for (const viewport of viewports) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}, ${palette}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme, palette })
        await settle(page, noReady)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme, palette))
      })
    }
  }
}

// The smallest phone, with the most under its chart, and a turned phone with its one line.
const SIZED = [
  { story: 'chart-phone--two-positions', width: 360, height: 640 },
  { story: 'chart-phone--landscape', width: 844, height: 390 },
]

for (const { story, width, height } of SIZED) {
  test(`${story} at ${width}x${height}, dark`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    await openStory(page, story, { theme: 'dark' })
    await settle(page)
    await expect(page).toHaveScreenshot(`${story}-${width}x${height}-dark.png`)
  })
}

// A stored bar replacing a streamed one, zoomed out below 1 px per bar (conflation on): the chart
// must reload the series instead of making a historical update, which Lightweight Charts rejects.
test('replacing a streamed bar while zoomed out does not throw', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.setViewportSize(VIEWPORTS.desktop)
  await openStory(page, 'chart-chartview--patch-older-bar-zoomed-out')
  await page.locator('[data-chart-ready="true"]').waitFor()
  await page.waitForFunction(
    () => (window as unknown as { __patchProbe?: unknown }).__patchProbe !== undefined,
  )
  const result = await page.evaluate(() =>
    (window as unknown as { __patchProbe: () => Promise<string> }).__patchProbe(),
  )
  expect(result).toBe('ok')
  expect(errors).toEqual([])
  await expect(page.getByTestId('probe-result')).toHaveText('ok')
})
