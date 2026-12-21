import { expect, test, type Page } from '@playwright/test'

import {
  openStory,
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
  { story: 'chart-chartview--loading', viewports: BOTH, themes: ['dark'] },
  { story: 'chart-chartview--empty', viewports: BOTH, themes: ['dark'] },
  { story: 'chart-chartview--error', viewports: BOTH, themes: ['dark'] },
  { story: 'chart-chartview--loading-older', viewports: DESKTOP, themes: ['dark'] },
  { story: 'chart-chartview--older-error', viewports: DESKTOP, themes: ['dark'] },
]

/** The chart has drawn its data, colours and font, and no crosshair is on it. */
async function settle(page: Page) {
  await page.locator('[data-chart-ready="true"]').waitFor()
  await page.mouse.move(0, 0)
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  )
}

for (const { story, viewports, themes, palette = 'standard' } of SHOTS) {
  for (const viewport of viewports) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}, ${palette}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme, palette })
        await settle(page)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme, palette))
      })
    }
  }
}
