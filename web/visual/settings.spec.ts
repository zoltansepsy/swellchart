import { expect, test, type Locator, type Page } from '@playwright/test'

import { openStory, shotName, VIEWPORTS, type Theme, type ViewportName } from './helpers.ts'

interface Shot {
  story: string
  viewports: ViewportName[]
  themes: Theme[]
  /** Waits for something that appears just after the story mounts. */
  ready?: (page: Page) => Promise<void>
  /**
   * The page's height, for a story with state that a remount loses. A full-page capture can size
   * the window to almost nothing for a moment, which a slow machine renders: the screen switches to
   * the phone layout and back, and the story is on its first tab again.
   */
  height?: number
}

const BOTH: ViewportName[] = ['phone', 'desktop']
const DESKTOP: ViewportName[] = ['desktop']
const DARK: Theme[] = ['dark']
const THEMES: Theme[] = ['dark', 'light']

const loaded = (name: string | RegExp) => async (page: Page) => {
  await page.getByRole('heading', { name }).first().waitFor()
}
/** A lazy section: its skeleton is gone and its content is there, not just the heading. */
const lazySection = (name: string, content: (page: Page) => Locator) => async (page: Page) => {
  await page.getByRole('heading', { name }).first().waitFor()
  await page.getByRole('status', { name: 'Loading settings' }).waitFor({ state: 'detached' })
  await content(page).first().waitFor()
}
/** The equity figures sit above the form and arrive with the account. */
const equity = async (page: Page) => {
  await loaded('Risk and sizing')(page)
  await page.getByRole('heading', { name: 'Equity for new plans' }).waitFor()
}
const dialog = async (page: Page) => {
  await page.getByRole('dialog').waitFor()
}

const SHOTS: Shot[] = [
  {
    story: 'settings-screen--overview',
    viewports: BOTH,
    themes: THEMES,
    ready: loaded(/Settings|Account/),
  },
  {
    story: 'settings-screen--admin-overview',
    viewports: DESKTOP,
    themes: DARK,
    ready: loaded('Account'),
  },
  {
    story: 'settings-screen--risk',
    viewports: BOTH,
    themes: THEMES,
    ready: loaded('Risk and sizing'),
  },
  { story: 'settings-screen--equity-manual', viewports: DESKTOP, themes: DARK, ready: equity },
  { story: 'settings-screen--equity-bybit', viewports: DESKTOP, themes: THEMES, ready: equity },
  { story: 'settings-screen--equity-bybit', viewports: ['phone'], themes: DARK, ready: equity },
  { story: 'settings-screen--equity-old', viewports: DESKTOP, themes: DARK, ready: equity },
  {
    story: 'settings-screen--equity-not-connected',
    viewports: DESKTOP,
    themes: DARK,
    ready: equity,
  },
  { story: 'settings-screen--alerts', viewports: BOTH, themes: THEMES, ready: loaded('Alerts') },
  {
    story: 'settings-screen--analysis',
    viewports: BOTH,
    themes: DARK,
    ready: lazySection('Analysis settings', (page) => page.getByRole('tablist')),
  },
  {
    story: 'settings-screen--analysis',
    viewports: DESKTOP,
    themes: ['light'],
    ready: lazySection('Analysis settings', (page) => page.getByRole('tablist')),
  },
  {
    story: 'settings-screen--analysis-waves',
    viewports: DESKTOP,
    themes: DARK,
    height: 2567,
    ready: async (page) => {
      await page.getByText('Nesting and confluence').first().waitFor()
    },
  },
  {
    story: 'settings-screen--members',
    viewports: BOTH,
    themes: THEMES,
    ready: lazySection('Members', (page) => page.getByRole('button', { name: 'Invite member' })),
  },
  {
    story: 'settings-screen--followed-instruments',
    viewports: BOTH,
    themes: DARK,
    ready: loaded('Followed instruments'),
  },
  {
    story: 'settings-screen--watched-instruments',
    viewports: DESKTOP,
    themes: DARK,
    ready: lazySection('Watched instruments', (page) => page.getByRole('switch')),
  },
  {
    story: 'settings-screen--loading',
    viewports: BOTH,
    themes: DARK,
    ready: async (page) => {
      await page.getByRole('status', { name: 'Loading settings' }).waitFor()
    },
  },
  {
    story: 'settings-screen--error',
    viewports: BOTH,
    themes: DARK,
    ready: async (page) => {
      await page.getByRole('alert').waitFor()
    },
  },
  {
    story: 'settings-form--with-errors',
    viewports: BOTH,
    themes: DARK,
    ready: async (page) => {
      await page.getByRole('button', { name: 'Save changes' }).waitFor()
    },
  },
  { story: 'settings-onetimepassword--default', viewports: BOTH, themes: THEMES, ready: dialog },
  {
    story: 'settings-telegram--not-linked',
    viewports: BOTH,
    themes: THEMES,
    ready: lazySection('Telegram', (page) => page.getByRole('button', { name: 'Link Telegram' })),
  },
  {
    story: 'settings-telegram--link-code',
    viewports: BOTH,
    themes: DARK,
    ready: async (page) => {
      await page.getByRole('link', { name: 'Open Telegram' }).waitFor()
    },
  },
  {
    story: 'settings-telegram--linked',
    viewports: BOTH,
    themes: THEMES,
    ready: lazySection('Telegram', (page) => page.getByRole('region', { name: 'Recent alerts' })),
  },
  {
    story: 'settings-telegram--blocked',
    viewports: DESKTOP,
    themes: DARK,
    ready: lazySection('Telegram', (page) => page.getByRole('button', { name: 'Link again' })),
  },
  {
    story: 'settings-bybit--not-connected',
    viewports: BOTH,
    themes: THEMES,
    ready: lazySection('Bybit connection', (page) => page.getByRole('button', { name: 'Connect' })),
  },
  {
    story: 'settings-bybit--connected',
    viewports: BOTH,
    themes: THEMES,
    ready: lazySection('Bybit connection', (page) => page.getByText('Key checks')),
  },
  {
    story: 'settings-bybit--stopped',
    viewports: BOTH,
    themes: DARK,
    ready: lazySection('Bybit connection', (page) => page.getByRole('button', { name: 'Connect' })),
  },
  {
    story: 'settings-bybit--not-set-up-admin',
    viewports: BOTH,
    themes: DARK,
    ready: lazySection('Bybit connection', (page) => page.getByText(/BYBIT_KEY_SEAL/)),
  },
]

for (const { story, viewports, themes, ready, height } of SHOTS) {
  for (const viewport of viewports) {
    for (const theme of themes) {
      test(`${story} at ${viewport}, ${theme}`, async ({ page }) => {
        const size = VIEWPORTS[viewport]
        await page.setViewportSize(height ? { ...size, height } : size)
        await openStory(page, story, { theme })
        await ready?.(page)
        await expect(page).toHaveScreenshot(shotName(story, viewport, theme), { fullPage: !height })
      })
    }
  }
}
