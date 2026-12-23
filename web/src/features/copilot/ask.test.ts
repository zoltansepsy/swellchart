import { describe, expect, it } from 'vitest'

import { ASK_VALUE, isQuestion, paletteFilter, questionFrom } from '@/features/copilot/ask'

describe('the Ask item', () => {
  it('reads the search as a question, unless it only names the item', () => {
    expect(questionFrom('  btc ')).toBe('btc')
    expect(questionFrom('copilot')).toBeNull()
    expect(questionFrom(' ')).toBeNull()
    expect([...questionFrom('🚀'.repeat(4_100))!]).toHaveLength(4_000)
  })

  it('ranks itself first for a question, else last but never hidden', () => {
    expect(isQuestion('why?')).toBe(true)
    expect(isQuestion('what is the plan')).toBe(true)
    expect(isQuestion('btc 4h')).toBe(false)
    expect(paletteFilter(ASK_VALUE, 'why?')).toBe(2)
    expect(paletteFilter(ASK_VALUE, 'btc')).toBeGreaterThan(0)
    expect(paletteFilter(ASK_VALUE, 'btc')).toBeLessThan(paletteFilter('BTCUSDT', 'btc'))
    expect(paletteFilter('BTCUSDT', 'xyz')).toBe(0)
  })
})
