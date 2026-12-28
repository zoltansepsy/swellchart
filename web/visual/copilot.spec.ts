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
  /** What to wait for before the shot: the panel is loaded on demand. */
  ready: (page: Page) => Promise<unknown>
}

const ALL: ViewportName[] = ['phone', 'tablet', 'desktop']
const DESKTOP: ViewportName[] = ['desktop']
const THEMES: Theme[] = ['dark', 'light']
const DARK: Theme[] = ['dark']

const text = (value: string | RegExp) => (page: Page) => page.getByText(value).first().waitFor()
const composer = text(/Analysis, not advice/)

const panel = (
  name: string,
  ready: Shot['ready'],
  themes: Theme[] = DARK,
  palette?: Palette,
): Shot => ({ story: `copilot-panel--${name}`, viewports: DESKTOP, themes, ready, palette })

const SHOTS: Shot[] = [
  panel('conversation', text("Numbers checked against the app's data"), THEMES),
  panel('conversation', text("Numbers checked against the app's data"), DARK, 'colorblind'),
  panel('explain', composer, THEMES),
  panel('numbers-removed', text(/1 removed/), THEMES),
  panel('cap-reached', text(/Edit question/), THEMES),
  panel('conversations', text('New answer'), THEMES),
  panel('waiting', text(/Checking the app's data/)),
  panel('checking', text(/Lost contact/)),
  panel('citation-not-found', text(/This gap was not found/)),
  panel('not-configured', text(/not configured/)),
  panel('conversations-empty', text('No conversations yet')),
  // The phone's sheet: a long answer and a table must fit its width.
  {
    story: 'copilot-panel--phone-answer',
    viewports: ['phone'],
    themes: DARK,
    ready: text("Numbers checked against the app's data"),
  },
  ...[
    { story: 'shell-layout--copilot-open', viewport: 'desktop' },
    { story: 'shell-layout--copilot-open-tablet', viewport: 'tablet' },
    { story: 'shell-layout--copilot-open-phone', viewport: 'phone' },
  ].map(({ story, viewport }): Shot => ({
    story,
    viewports: ALL.filter((v) => v === viewport),
    themes: THEMES,
    ready: text("Numbers checked against the app's data"),
  })),
]

for (const { story, viewports, themes, palette = 'standard', ready } of SHOTS) {
  for (const viewport of viewports) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}, ${palette}`, async ({ page }) => {
        await page.setViewportSize(VIEWPORTS[viewport])
        await openStory(page, story, { theme, palette })
        await ready(page)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme, palette))
      })
    }
  }
}
