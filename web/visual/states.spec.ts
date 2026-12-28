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
  /** Waits for something that appears just after the story mounts. */
  ready?: (page: Page) => Promise<void>
}

const BOTH: ViewportName[] = ['phone', 'desktop']
const THEMES: Theme[] = ['dark', 'light']

const SHOTS: Shot[] = [
  { story: 'states-emptystate--default', viewports: BOTH, themes: THEMES },
  { story: 'states-errorstate--default', viewports: BOTH, themes: THEMES },
  { story: 'states-skeletons--all', viewports: BOTH, themes: THEMES },
  { story: 'live-staledatabanner--bybit-account', viewports: BOTH, themes: ['dark'] },
  { story: 'live-staledatabanner--one-feed', viewports: BOTH, themes: THEMES },
  { story: 'live-notificationtray--open', viewports: BOTH, themes: THEMES },
  {
    story: 'live-notificationtray--follows-none',
    viewports: BOTH,
    themes: ['dark'],
    ready: async (page) => {
      await page.getByRole('link', { name: 'Choose markets' }).waitFor()
    },
  },
  {
    story: 'live-liveprice--directions',
    viewports: BOTH,
    themes: THEMES,
    ready: async (page) => {
      await page.locator('[data-direction="up"]').waitFor()
      await page.locator('[data-direction="down"]').waitFor()
    },
  },
  {
    story: 'components-bottomsheet--half',
    viewports: ['phone'],
    themes: THEMES,
    ready: async (page) => {
      await page.getByRole('dialog').waitFor()
    },
  },
  // The colour-blind palette: price direction and the colour tokens.
  {
    story: 'live-liveprice--directions',
    viewports: ['desktop'],
    themes: ['dark'],
    palette: 'colorblind',
    ready: async (page) => {
      await page.locator('[data-direction="up"]').waitFor()
    },
  },
  { story: 'design-tokens--all', viewports: ['desktop'], themes: ['dark'], palette: 'colorblind' },
]

for (const { story, viewports, themes, palette = 'standard', ready } of SHOTS) {
  for (const viewport of viewports) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}, ${palette}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme, palette })
        await ready?.(page)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme, palette))
      })
    }
  }
}
