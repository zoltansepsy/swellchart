import { expect, test, type Page } from '@playwright/test'

import { openStory, shotName, VIEWPORTS, type Theme, type ViewportName } from './helpers.ts'

/**
 * The inspector, the sheet and the drawer load their content's code with its first use, so a shot
 * waits for that content. (The stand-in chart is a skeleton for good: no wait for "no skeleton".)
 */
const panels = async (page: Page) => {
  await page.getByText('Likelihood', { exact: true }).waitFor()
  await page.getByRole('table', { name: /^CME gaps/ }).waitFor()
}
const planSheet = async (page: Page) => {
  await page.getByRole('dialog').getByRole('term').filter({ hasText: 'Entry' }).first().waitFor()
}

const SHELL: {
  story: string
  viewport: ViewportName
  themes: Theme[]
  ready?: (page: Page) => Promise<void>
}[] = [
  { story: 'shell-layout--desktop', viewport: 'desktop', themes: ['dark', 'light'] },
  {
    story: 'shell-layout--desktop-panels-open',
    viewport: 'desktop',
    themes: ['dark'],
    ready: panels,
  },
  { story: 'shell-layout--tablet', viewport: 'tablet', themes: ['dark'] },
  { story: 'shell-layout--phone', viewport: 'phone', themes: ['dark', 'light'] },
  {
    story: 'shell-layout--phone-detail-sheet',
    viewport: 'phone',
    themes: ['dark'],
    ready: planSheet,
  },
]

for (const { story, viewport, themes, ready } of SHELL) {
  for (const theme of themes) {
    test(`${story} at ${viewport}, ${theme}`, async ({ page }) => {
      await page.setViewportSize(VIEWPORTS[viewport])
      await openStory(page, story, { theme })
      await ready?.(page)
      await expect(page).toHaveScreenshot(shotName(story, viewport, theme))
    })
  }
}
