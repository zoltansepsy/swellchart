/** How the command palette reads its search as a question for the copilot. */
import { defaultFilter } from 'cmdk'

import { MESSAGE_MAX } from '@/lib/copilot'

export const ASK_VALUE = 'Ask the copilot'

/** The typed text as a question; null when blank or when it only matches the item's own name. */
export function questionFrom(search: string): string | null {
  const text = search.trim()
  if (text === '' || ASK_VALUE.toLowerCase().includes(text.toLowerCase())) return null
  return [...text].slice(0, MESSAGE_MAX).join('')
}

/** Ends with "?" or has at least four words. */
export function isQuestion(search: string): boolean {
  const text = search.trim()
  return text.endsWith('?') || text.split(/\s+/).length >= 4
}

/** The palette's filter: the Ask item is always offered, first for a question and else last. */
export function paletteFilter(value: string, search: string, keywords?: string[]): number {
  if (value !== ASK_VALUE || questionFrom(search) === null) {
    const score = defaultFilter(value, search, keywords)
    // A word's explanation never stands before the market, screen or switch of that name.
    return value.startsWith('Help: ') ? score / 2 : score
  }
  // Above 1, the best a match scores; a score of 0 would hide the item.
  return isQuestion(search) ? 2 : Number.MIN_VALUE
}
