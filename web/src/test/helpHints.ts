/** The help panel's lists against the hints a screen really shows. Test code only. */
import { TERM_TEXTS, type Screen } from '@/features/help/termTexts'
import type { TermKey } from '@/features/help/terms'

export const hints = () =>
  [...document.querySelectorAll('[data-hint]')].map((e) => e.getAttribute('data-hint') as TermKey)

/** The hints on the page whose `used` list does not name `screen`. */
export const unlisted = (screen: Screen) =>
  [...new Set(hints())].filter((term) => !TERM_TEXTS[term].used.includes(screen))
