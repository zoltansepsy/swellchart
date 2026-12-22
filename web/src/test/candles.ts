import type { UTCTimestamp } from 'lightweight-charts'

import type { Bar } from '@/features/chart/candles'
import type { CandlesState } from '@/features/chart/useCandles'
import { TF_SECONDS } from '@/features/chart/candles'
import type { Timeframe } from '@/lib/contract'
import type { Candle } from '@/lib/market'

/** A small deterministic PRNG, so screenshots and tests see the same bars every run. */
export function mulberry32(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

interface FixtureOptions {
  count: number
  tf: Timeframe
  /** The time just after the last bar's open (exclusive), ISO. */
  end?: string
  start?: number
  seed?: number
  /** Per-bar standard move, as a fraction of price. */
  volatility?: number
  /** Flags two bars as spikes. */
  withSpike?: boolean
}

/** Bars on the timeframe grid ending just before `end`, oldest first. */
export function fixtureBars({
  count,
  tf,
  end = '2026-12-21T00:00:00Z',
  start = 100_000,
  seed = 7,
  volatility = 0.012,
  withSpike = false,
}: FixtureOptions): Bar[] {
  const step = TF_SECONDS[tf]
  const lastOpen = Math.floor(Date.parse(end) / 1000 / step) * step - step
  const rand = mulberry32(seed)
  const bars: Bar[] = []
  let price = start
  for (let i = 0; i < count; i++) {
    const open = price
    const drift = (rand() - 0.5) * 2 * volatility * open
    const close = Math.max(1, open + drift + Math.sin(i / 40) * volatility * open * 0.3)
    const high = Math.max(open, close) * (1 + rand() * volatility * 0.5)
    const low = Math.min(open, close) * (1 - rand() * volatility * 0.5)
    const round = (n: number) => Math.round(n * 100) / 100
    bars.push({
      time: (lastOpen - (count - 1 - i) * step) as UTCTimestamp,
      open: round(open),
      high: round(high),
      low: round(low),
      close: round(close),
      volume: Math.round(50 + rand() * 950),
      spike: false,
    })
    price = close
  }
  if (withSpike && count > 20) {
    for (const i of [count - 12, count - 5]) {
      const bar = bars[i]
      if (bar) bars[i] = { ...bar, high: bar.high * 1.04, spike: true }
    }
  }
  return bars
}

export function toCandle(bar: Bar): Candle {
  return {
    ts_open: new Date(bar.time * 1000).toISOString().replace('.000Z', 'Z'),
    o: bar.open,
    h: bar.high,
    l: bar.low,
    c: bar.close,
    v: bar.volume,
    contract_symbol: null,
    is_spike: bar.spike,
  }
}

export function fixtureCandles(options: FixtureOptions): Candle[] {
  return fixtureBars(options).map(toCandle)
}

/** Candle state for a story: the bars, loaded and settled. */
export function candlesState(
  history: readonly Bar[],
  over: Partial<CandlesState> = {},
): CandlesState {
  return {
    key: 'story',
    status: 'success',
    error: null,
    history,
    recent: [],
    hasOlder: true,
    loadingOlder: false,
    olderError: null,
    loadOlder: () => {},
    retry: () => {},
    refreshRecent: () => {},
    ...over,
  }
}
