/** Invented market cap samples. */
import type { CapPeriod, MarketCap } from '@/features/marketCap/api'

const DAY = 86_400_000
const END = Date.parse('2027-01-10T00:00:00Z')

/** Daily periods ending on 10 Jan 2027, the newest at 2.09 trillion with 60 % Bitcoin. */
export function capPeriods(count: number): CapPeriod[] {
  return Array.from({ length: count }, (_, i) => {
    const back = count - 1 - i
    return {
      ts: new Date(END - back * DAY).toISOString(),
      total_usd: (2.09 - back * 0.004 + Math.sin(back / 5) * 0.05) * 1e12,
      btc_percent: 60,
      last_ts: new Date(END - back * DAY + DAY - 300_000).toISOString(),
    }
  })
}

export function capData(over: Partial<MarketCap> = {}): MarketCap {
  return {
    as_of: '2027-01-10T12:00:00Z',
    tf: '1d',
    source: 'coinmarketcap',
    source_name: 'CoinMarketCap',
    source_url: 'https://coinmarketcap.com',
    state: 'ok',
    reason: null,
    not_updating_since: null,
    shown_until: null,
    collected_since: '2017-08-17T00:00:00Z',
    read_at: '2027-01-10T12:00:00Z',
    periods: capPeriods(90),
    has_more: false,
    ...over,
  }
}
