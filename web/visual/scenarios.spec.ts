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
}

const BOTH: ViewportName[] = ['phone', 'desktop']
const ALL: ViewportName[] = ['phone', 'tablet', 'desktop']
const DESKTOP: ViewportName[] = ['desktop']
const THEMES: Theme[] = ['dark', 'light']

const screen = async (page: Page) => {
  await page.getByRole('heading', { level: 1, name: 'Wave counts' }).waitFor()
  await page
    .locator('#storybook-root')
    .locator('ul > li, [role="status"], [role="alert"], h2')
    .first()
    .waitFor()
}
const details = async (page: Page) => {
  await page.locator('#storybook-root').locator('h3, [role="status"], h2').first().waitFor()
}

const SHOTS: Shot[] = [
  // The chart with five counts, rank 1 highlighted.
  { story: 'chart-scenarios--default', viewports: BOTH, themes: THEMES, ready: 'chart' },
  {
    story: 'chart-scenarios--default',
    viewports: DESKTOP,
    themes: ['dark'],
    palette: 'colorblind',
    ready: 'chart',
  },
  {
    story: 'chart-scenarios--candidate-highlighted',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: 'chart',
  },
  {
    story: 'chart-scenarios--picker-states',
    viewports: DESKTOP,
    themes: ['light'],
    ready: async (page) => {
      await page.getByText('No wave counts on 1d yet').waitFor()
    },
  },
  // A count shown whole, every wave named: five waves, and a zigzag beside a position and a plan.
  ...['chart-whole-count--five-waves', 'chart-whole-count--zigzag'].flatMap((story): Shot[] => [
    { story, viewports: BOTH, themes: ['dark'], ready: 'chart' },
    { story, viewports: DESKTOP, themes: ['light'], ready: 'chart' },
  ]),
  // The Scenarios screen.
  { story: 'scenarios-screen--default', viewports: ALL, themes: THEMES, ready: screen },
  {
    story: 'scenarios-screen--candidates-closed',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: screen,
  },
  { story: 'scenarios-screen--loading', viewports: BOTH, themes: ['dark'], ready: screen },
  { story: 'scenarios-screen--empty', viewports: BOTH, themes: ['dark'], ready: screen },
  { story: 'scenarios-screen--error', viewports: BOTH, themes: ['dark'], ready: screen },
  // The inspector's view of one count.
  { story: 'scenarios-details--default', viewports: DESKTOP, themes: THEMES, ready: details },
  { story: 'scenarios-details--default', viewports: ['phone'], themes: ['dark'], ready: details },
  { story: 'scenarios-details--invalidated', viewports: DESKTOP, themes: ['dark'], ready: details },
  { story: 'scenarios-details--not-found', viewports: DESKTOP, themes: ['dark'], ready: details },
  {
    story: 'scenarios-details--correction-in-progress',
    viewports: DESKTOP,
    themes: THEMES,
    ready: details,
  },
  { story: 'scenarios-details--list-loaded', viewports: DESKTOP, themes: ['dark'], ready: details },
  {
    story: 'scenarios-details--level-passed',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: details,
  },
  {
    story: 'scenarios-details--target-passed',
    viewports: DESKTOP,
    themes: ['dark'],
    ready: details,
  },
]

for (const { story, viewports, themes, palette = 'standard', ready } of SHOTS) {
  for (const viewport of viewports) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}, ${palette}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme, palette })
        if (ready === 'chart') await settle(page)
        else await ready(page)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme, palette))
      })
    }
  }
}
