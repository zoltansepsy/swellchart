import type { Page } from '@playwright/test'

export const VIEWPORTS = {
  phone: { width: 390, height: 844 },
  tablet: { width: 1024, height: 768 },
  desktop: { width: 1440, height: 900 },
} as const

export const FIXED_NOW = new Date('2026-12-21T15:00:00Z')

export type ViewportName = keyof typeof VIEWPORTS
export type Theme = 'dark' | 'light'
export type Palette = 'standard' | 'colorblind'

/** Opens one story full-page, in a theme and palette, after fonts and the theme class are ready. */
export async function openStory(
  page: Page,
  id: string,
  {
    theme = 'dark',
    palette = 'standard',
    fakeClock = true,
  }: { theme?: Theme; palette?: Palette; fakeClock?: boolean } = {},
) {
  // Times such as "no new bar since 13:58" depend on today's date; fix the clock for every run.
  // (Performance runs keep the real clock: the fake one quantises animation frames.)
  if (fakeClock) await page.clock.setFixedTime(FIXED_NOW)
  // No exchange, API or other host: stories have their data, and a picture must not depend on a
  // feed. A socket stays mocked and silent, so a live chart looks the same on every run.
  await page.route(
    (url) => url.hostname !== '127.0.0.1',
    (route) => route.abort(),
  )
  await page.routeWebSocket(/.*/, () => {})
  await page.goto(`/iframe.html?id=${id}&viewMode=story&globals=theme:${theme};palette:${palette}`)
  // Attached, not visible: a story that is only a portal (a sheet) leaves the root empty.
  await page.locator('#storybook-root > *').first().waitFor({ state: 'attached' })
  await page.waitForFunction(
    (t) => document.documentElement.classList.contains('dark') === (t === 'dark'),
    theme,
  )
  await page.evaluate(() => document.fonts.ready)
}

/** The baseline's file name: story, viewport, theme and palette. */
export function shotName(
  name: string,
  viewport: ViewportName,
  theme: Theme,
  palette: Palette = 'standard',
) {
  return `${name}-${viewport}-${theme}${palette === 'colorblind' ? '-colorblind' : ''}.png`
}

/** The chart has drawn its data, colours and font, and no crosshair is on it (the mouse has not moved, so none is drawn). */
export async function settle(page: Page, noReady = false) {
  if (!noReady) await page.locator('[data-chart-ready="true"]').waitFor()
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  )
}
