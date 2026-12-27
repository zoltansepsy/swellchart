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

/** The connected account's positions on the chart. */
interface Shot {
  story: string
  viewports: ViewportName[]
  themes: Theme[]
  palette?: Palette
  /** What the story opens by itself, waited for before the picture. */
  shows?: 'dialog' | 'chart-hint'
}

const DESKTOP: ViewportName[] = ['desktop']
const THEMES: Theme[] = ['dark', 'light']
const DARK: Theme[] = ['dark']

const SHOTS: Shot[] = [
  { story: 'chart-positions--long', viewports: DESKTOP, themes: THEMES },
  { story: 'chart-positions--long', viewports: ['phone'], themes: DARK },
  { story: 'chart-positions--with-plan', viewports: DESKTOP, themes: THEMES },
  { story: 'chart-positions--with-plan', viewports: ['phone'], themes: DARK },
  { story: 'chart-positions--with-plan', viewports: DESKTOP, themes: DARK, palette: 'colorblind' },
  { story: 'chart-positions--short', viewports: DESKTOP, themes: DARK },
  { story: 'chart-positions--no-stop', viewports: DESKTOP, themes: DARK },
  { story: 'chart-positions--hedge', viewports: DESKTOP, themes: DARK },
  { story: 'chart-positions--old', viewports: DESKTOP, themes: DARK },
  { story: 'chart-positions--other-market', viewports: DESKTOP, themes: DARK },
  {
    story: 'chart-positions--list',
    viewports: ['desktop', 'phone'],
    themes: DARK,
    shows: 'dialog',
  },
  {
    story: 'chart-positions--card',
    viewports: ['desktop', 'phone'],
    themes: DARK,
    shows: 'chart-hint',
  },
]

for (const { story, viewports, themes, palette = 'standard', shows } of SHOTS) {
  for (const viewport of viewports) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}, ${palette}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme, palette })
        await settle(page)
        if (shows === 'dialog') await page.getByRole('dialog').waitFor()
        if (shows === 'chart-hint') await page.getByTestId('chart-hint').waitFor()
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme, palette), {
          animations: 'disabled',
        })
      })
    }
  }
}
