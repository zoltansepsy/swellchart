import { describe, expect, it } from 'vitest'

import {
  FIRST,
  HIDDEN,
  KEYS,
  onScreen,
  screenOf,
  searchTerms,
  showScreen,
  termName,
} from './search'
import { TERM_TEXTS } from './termTexts'
import { SHOW_VIEW_SETTING } from '@/features/settings/personalFields'
import type { TermKey } from './terms'

describe('help search', () => {
  it.each<[string, TermKey]>([
    ['Inv', 'invalid'],
    ['FVG', 'fair-value-gap'],
    ['R:R', 'reward-to-risk'],
    ['T1', 'target'],
    ['expectancy', 'average-result'],
    ['win rate', 'won'],
    ['drawdown', 'worst-drop'],
    ['liquidation', 'liquidation'],
    ['scenario', 'wave-count'],
    ['implied volatility', 'expected-swings'],
  ])('finds %s', (query, term) => {
    expect(searchTerms(query, TERM_TEXTS)[0]).toBe(term)
  })

  it('finds every term by its own name', () => {
    for (const key of KEYS) expect(searchTerms(termName(key), TERM_TEXTS), key).toContain(key)
  })

  it('matches two letters only from the start of a name', () => {
    expect(searchTerms('zz', TERM_TEXTS)).toEqual([])
    expect(searchTerms('  ', TERM_TEXTS)).toEqual([])
    expect(searchTerms('a.*(', TERM_TEXTS)).toEqual([])
  })

  it('leaves out the views while the app has none', () => {
    expect(HIDDEN.includes('view')).toBe(!SHOW_VIEW_SETTING)
    expect(searchTerms('view', TERM_TEXTS)).not.toContain('view')
  })

  it('lists for each screen its own words, the first ones among them', () => {
    for (const screen of Object.keys(FIRST) as (keyof typeof FIRST)[]) {
      const { first, rest } = onScreen(screen, TERM_TEXTS)
      // A first word that the screen does not use would drop out silently.
      expect(first, screen).toEqual(FIRST[screen])
      for (const key of [...first, ...rest]) expect(TERM_TEXTS[key].used).toContain(screen)
    }
  })

  it('knows the screen of a path, and where a word is shown', () => {
    expect(screenOf('/scenarios')).toBe('counts')
    expect(screenOf('/backtests/calibration/3')).toBe('backtests')
    expect(screenOf('/account')).toBe('bybit')
    expect(showScreen(['gaps', 'chart'], 'chart')).toBe('chart')
    expect(showScreen(['gaps', 'chart'], 'plans')).toBe('gaps')
  })
})
