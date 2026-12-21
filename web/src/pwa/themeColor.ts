import type { Theme } from '@/stores/ui'

/**
 * Hex copies of the --background token in each theme, for the browser chrome and the manifest.
 * pwa/manifest.test.ts checks they still match tokens.css.
 */
export const THEME_COLORS: Record<Theme, string> = {
  dark: '#121315',
  light: '#f9fafb',
}

/** Colours the browser's address bar and the installed app's title bar. */
export function setThemeColor(theme: Theme, doc: Document = document) {
  doc.querySelector('meta[name="theme-color"]')?.setAttribute('content', THEME_COLORS[theme])
}
