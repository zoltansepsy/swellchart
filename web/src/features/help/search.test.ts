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
import type { Screen } from './termTexts'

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

  it.each<[string, TermKey]>([
    ['wave counts', 'wave-count'],
    ['targets', 'target'],
    ['plans', 'plan'],
    ['gaps', 'cme-gap'],
    ['stops', 'stop'],
    ['scenarios', 'wave-count'],
    ['FVGs', 'fair-value-gap'],
    ['drawdowns', 'worst-drop'],
    ['liquidaton', 'liquidation'],
    ['levrage', 'leverage'],
    ['weekend gap', 'cme-gap'],
    ['TP1', 'target'],
    ['unrealized', 'unrealised'],
    ['color', 'candle'],
    ['R/R', 'reward-to-risk'],
    ['stop-loss', 'stop'],
    ['win-rate', 'won'],
    ['two candle lengths point different ways', 'different-ways'],
  ])('puts the right word first for %s', (query, term) => {
    expect(searchTerms(query, TERM_TEXTS)[0]).toBe(term)
  })

  it('lists on a screen what the screen has', () => {
    const words = (at: Screen) => {
      const { first, rest } = onScreen(at, TERM_TEXTS)
      return [...first, ...rest]
    }
    expect(words('road-maps')).toContain('cme-gap')
    expect(words('plans')).toEqual(expect.arrayContaining(['wave-count', 'degree']))
    expect(words('market-cap')).not.toContain('timeframe')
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
