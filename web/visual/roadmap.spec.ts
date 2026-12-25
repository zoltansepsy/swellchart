import { expect, test, type Page } from '@playwright/test'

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
  /** What to wait for before the shot: the chart drawing, or a landmark in the page. */
  ready: 'chart' | ((page: Page) => Promise<void>)
  fullPage?: boolean
}

const BOTH: ViewportName[] = ['phone', 'desktop']
const DESKTOP: ViewportName[] = ['desktop']
const THEMES: Theme[] = ['dark', 'light']

const screen = async (page: Page) => {
  await page
    .locator('#storybook-root')
    .locator('article, [role="status"]:not(.sr-only), [role="alert"], h2')
    .first()
    .waitFor()
}
/** The open form takes the focus, which scrolls to it: a shot taken earlier shows another part. */
const form = async (page: Page) => {
  await page.locator('#storybook-root form input:focus').waitFor()
}

/** The engine block and a zone's levels have no landmark of their own. */
const engine = async (page: Page) => {
  await page
    .locator('#storybook-root')
    .locator('p, [role="status"], [role="alert"]')
    .first()
    .waitFor()
}

const SHOTS: Shot[] = [
  { story: 'road-maps-engine--agreeing', viewports: BOTH, themes: THEMES, ready: engine },
  { story: 'road-maps-engine--disagreeing', viewports: BOTH, themes: THEMES, ready: engine },
  { story: 'road-maps-engine--no-counts', viewports: BOTH, themes: ['dark'], ready: engine },
  { story: 'road-maps-engine--not-analysed', viewports: BOTH, themes: ['dark'], ready: engine },
  { story: 'road-maps-engine--loading', viewports: DESKTOP, themes: ['dark'], ready: engine },
  { story: 'road-maps-engine--failed', viewports: DESKTOP, themes: ['dark'], ready: engine },
  { story: 'road-maps-engine--zone-levels', viewports: BOTH, themes: THEMES, ready: engine },
  { story: 'road-maps-engine--nothing-in-zone', viewports: BOTH, themes: THEMES, ready: engine },
  { story: 'road-maps-engine--zone-loading', viewports: DESKTOP, themes: ['dark'], ready: engine },
  { story: 'road-maps-engine--zone-error', viewports: DESKTOP, themes: ['dark'], ready: engine },
  { story: 'road-maps-screen--default', viewports: BOTH, themes: THEMES, ready: screen },
  { story: 'road-maps-screen--loading', viewports: DESKTOP, themes: ['dark'], ready: screen },
  { story: 'road-maps-screen--empty', viewports: BOTH, themes: ['dark'], ready: screen },
  { story: 'road-maps-screen--failed', viewports: DESKTOP, themes: ['dark'], ready: screen },
  { story: 'road-maps-screen--form', viewports: BOTH, themes: ['dark'], ready: form },
  { story: 'road-maps-screen--cancelled', viewports: DESKTOP, themes: ['light'], ready: screen },
  { story: 'road-maps-screen--details', viewports: DESKTOP, themes: THEMES, ready: screen },
  { story: 'chart-road-map--weekly', viewports: BOTH, themes: THEMES, ready: 'chart' },
  { story: 'chart-road-map--weekly-log', viewports: DESKTOP, themes: ['dark'], ready: 'chart' },
  { story: 'chart-road-map--daily', viewports: BOTH, themes: ['dark'], ready: 'chart' },
  { story: 'chart-road-map--four-hours', viewports: DESKTOP, themes: ['dark'], ready: 'chart' },
  { story: 'chart-road-map--whole', viewports: BOTH, themes: ['dark'], ready: 'chart' },
  { story: 'chart-road-map--whole-log', viewports: BOTH, themes: THEMES, ready: 'chart' },
  { story: 'chart-road-map--second-stage', viewports: DESKTOP, themes: ['dark'], ready: 'chart' },
  {
    story: 'chart-road-map--whole-log',
    viewports: DESKTOP,
    themes: ['dark'],
    palette: 'colorblind',
    ready: 'chart',
  },
  { story: 'chart-road-map--cancelled', viewports: DESKTOP, themes: ['dark'], ready: 'chart' },
  { story: 'chart-road-map--other-market', viewports: BOTH, themes: ['dark'], ready: 'chart' },
]

for (const { story, viewports, themes, palette = 'standard', ready, fullPage } of SHOTS) {
  for (const viewport of viewports) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}, ${palette}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme, palette })
        if (ready === 'chart') await settle(page)
        else await ready(page)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme, palette), { fullPage })
      })
    }
  }
}
