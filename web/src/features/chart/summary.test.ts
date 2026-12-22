import { describe, expect, it } from 'vitest'

import { chartSummary, type SummaryStats } from '@/features/chart/summary'

const meta = {
  name: 'BTCUSDT · Binance spot',
  tf: '1d' as const,
  decimals: 2,
  liveLabel: 'Prices update live.',
}
const stats: SummaryStats = {
  count: 1000,
  firstTime: Date.UTC(2024, 2, 27) / 1000,
  lastTime: Date.UTC(2026, 11, 21) / 1000,
  lastClose: 104250.5,
  prevClose: 102960.2,
  low: 95120,
  high: 108400,
}

describe('chartSummary', () => {
  it('says so without bars', () => {
    expect(chartSummary(null, meta)).toBe('BTCUSDT · Binance spot, 1d candles. No candles loaded.')
    expect(chartSummary({ ...stats, count: 0 }, meta)).toContain('No candles loaded.')
  })

  it('describes one bar', () => {
    const text = chartSummary({ ...stats, count: 1, prevClose: null }, meta)
    expect(text).toContain('1 bar on 27 Mar 2024.')
    expect(text).toContain('Last price 104,250.50.')
    expect(text).not.toContain('ranged')
  })

  it('describes the normal case with grouping and decimals', () => {
    const text = chartSummary(stats, meta)
    expect(text).toContain('1,000 bars from 27 Mar 2024 to 21 Dec 2026.')
    expect(text).toContain('Last price 104,250.50, up 1.25% from the previous close.')
    expect(text).toContain('ranged from 95,120.00 to 108,400.00.')
    expect(text).toContain('Prices update live.')
    expect(text).toContain('left and right arrow keys')
  })

  it('says down and unchanged', () => {
    expect(chartSummary({ ...stats, prevClose: 110000 }, meta)).toContain('down 5.23% from')
    expect(chartSummary({ ...stats, prevClose: 104250.5 }, meta)).toContain(
      'unchanged from the previous close.',
    )
  })

  it('gives intraday times in the same zone as the readout', () => {
    const intraday = { ...meta, tf: '15m' as const, timeZone: 'Europe/Budapest' }
    const last = Date.UTC(2026, 11, 21, 22, 45) / 1000
    const text = chartSummary({ ...stats, firstTime: last - 900 * 4, lastTime: last }, intraday)
    expect(text).toContain('to 21 Dec 2026 23:45.')
  })

  it('appends extra lines in order', () => {
    const text = chartSummary(stats, meta, ['First extra.', 'Second extra.'])
    expect(text.indexOf('First extra.')).toBeLessThan(text.indexOf('Second extra.'))
    expect(text.indexOf('Second extra.')).toBeLessThan(text.indexOf('Use the left'))
  })
})
