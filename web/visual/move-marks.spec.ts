import { expect, test } from '@playwright/test'

import { openStory, settle, shotName, VIEWPORTS, type Theme, type ViewportName } from './helpers.ts'

interface Shot {
  story: string
  viewport: ViewportName
  themes: Theme[]
  /** The card, opened as the keyboard does; and then one move of it. */
  card?: 'group' | 'one'
}

const BOTH: Theme[] = ['dark', 'light']
const DARK: Theme[] = ['dark']
const SHOTS: Shot[] = [
  { story: 'chart-move-marks--none', viewport: 'desktop', themes: DARK },
  { story: 'chart-move-marks--one', viewport: 'desktop', themes: DARK },
  { story: 'chart-move-marks--close-together', viewport: 'desktop', themes: BOTH },
  { story: 'chart-move-marks--week', viewport: 'desktop', themes: DARK },
  { story: 'chart-move-marks--quarter', viewport: 'desktop', themes: DARK },
  { story: 'chart-move-marks--phone', viewport: 'phone', themes: BOTH },
  { story: 'chart-move-marks--beside-positions', viewport: 'desktop', themes: DARK },
  { story: 'chart-move-marks--close-together', viewport: 'desktop', themes: BOTH, card: 'group' },
  { story: 'chart-move-marks--close-together', viewport: 'desktop', themes: DARK, card: 'one' },
  { story: 'chart-move-marks--phone', viewport: 'phone', themes: DARK, card: 'group' },
  { story: 'chart-move-marks--phone', viewport: 'phone', themes: BOTH, card: 'one' },
]

for (const { story, viewport, themes, card } of SHOTS) {
  for (const theme of themes) {
    const name = card ? `${story}-${card}` : story
    test(`${name} at ${viewport}, ${theme}`, async ({ page }) => {
      await page.setViewportSize(VIEWPORTS[viewport])
      await openStory(page, story, { theme })
      await settle(page)
      if (card) {
        await page.getByRole('button', { name: 'Sudden moves in view' }).focus()
        await page.keyboard.press('Enter')
        const dialog = page.getByRole('dialog')
        await dialog.waitFor()
        if (card === 'one') {
          await dialog
            .getByRole('button', { name: /^Open: / })
            .first()
            .click()
          await dialog.getByText('Usual move').waitFor()
        }
      }
      await expect(page).toHaveScreenshot(shotName(name, viewport, theme))
    })
  }
}
