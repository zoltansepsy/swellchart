import { describe, expect, it } from 'vitest'

import { TF_SECONDS } from '@/features/chart/candles'
import {
  REPLAY_DOMAIN_BARS,
  cutIndex,
  effectiveTime,
  initialReplayTime,
  replayDomain,
  snapIndex,
  snapTime,
  stepTime,
  stepTimeframe,
} from '@/features/mtf/replay/domain'
import { fixtureBars } from '@/test/candles'
import { fixtureDetail } from '@/test/scenarioFixtures'
import { mtfScenarios } from '@/test/mtfFixtures'

const bars = fixtureBars({ count: 1500, tf: '1h' })
const last = bars.at(-1)!

describe('replayDomain', () => {
  it('lists the closes of closed bars only, excluding the forming one', () => {
    const now = last.time + 1800 // half way through the newest bar
    const domain = replayDomain(bars, '1h', now)
    expect(domain.at(-1)).toBe(bars.at(-2)!.time + 3600)
  })

  it('includes the bar that closes exactly now, and is capped at 1,000', () => {
    const domain = replayDomain(bars, '1h', last.time + 3600)
    expect(domain.at(-1)).toBe(last.time + 3600)
    expect(domain).toHaveLength(REPLAY_DOMAIN_BARS)
    expect(domain[0]).toBe(bars.at(-1000)!.time + 3600)
  })

  it('is empty without closed bars', () => {
    expect(replayDomain([], '1h', 100)).toEqual([])
    expect(replayDomain(bars.slice(-1), '1h', last.time + 1)).toEqual([])
  })
})

describe('snapTime and stepTime', () => {
  const domain = [100, 200, 300, 400]
  it('snaps to the largest point at or before, else the first', () => {
    expect(snapTime(domain, 250)).toBe(200)
    expect(snapTime(domain, 300)).toBe(300)
    expect(snapTime(domain, 50)).toBe(100)
    expect(snapTime(domain, 900)).toBe(400)
    expect(snapIndex(domain, 250)).toBe(1)
  })
  it('steps along the domain and clamps at its ends', () => {
    expect(stepTime(domain, 200, 1)).toBe(300)
    expect(stepTime(domain, 200, -1)).toBe(100)
    expect(stepTime(domain, 100, -1)).toBe(100)
    expect(stepTime(domain, 400, 1)).toBe(400)
    expect(stepTime([], 5, 1)).toBe(5)
  })
})

describe('cutIndex', () => {
  it.each(['15m', '4h', '1w'] as const)(
    'excludes the bar that closes after T and includes the one closing at T (%s)',
    (tf) => {
      const series = fixtureBars({ count: 40, tf })
      const step = TF_SECONDS[tf]
      const closing = series[10]!.time + step
      expect(cutIndex(series, tf, closing)).toBe(11)
      expect(cutIndex(series, tf, closing - 1)).toBe(10)
      expect(cutIndex(series, tf, series[0]!.time + step - 1)).toBe(0)
      expect(cutIndex(series, tf, series.at(-1)!.time + step + 5)).toBe(40)
    },
  )
})

describe('stepTimeframe', () => {
  const four = mtfScenarios()['4h'][0]!
  it("is the selected count's timeframe when its chart is shown, else the main one", () => {
    expect(stepTimeframe({ selected: four, visible: ['1w', '1d', '4h', '1h'], main: '1d' })).toBe(
      '4h',
    )
    expect(stepTimeframe({ selected: four, visible: ['1d'], main: '1d' })).toBe('1d')
    expect(stepTimeframe({ selected: null, visible: ['1d', '4h'], main: '1d' })).toBe('1d')
  })
})

describe('initialReplayTime', () => {
  const domain = Array.from({ length: 300 }, (_, i) => 1000 + i * 100)
  const scenario = mtfScenarios()['4h'][0]!
  const detailAt = (seconds: number) => {
    const d = fixtureDetail(scenario)
    return { ...d, history: [{ ...d.history[0]!, as_of: new Date(seconds * 1000).toISOString() }] }
  }
  it("starts at the count's oldest snapshot when it is inside the domain", () => {
    expect(initialReplayTime(domain, detailAt(1000 + 50 * 100 + 30))).toBe(1000 + 50 * 100)
  })
  it('starts 100 bars back without a detail or when the snapshot is older than the domain', () => {
    expect(initialReplayTime(domain, undefined)).toBe(domain[200])
    expect(initialReplayTime(domain, detailAt(10))).toBe(domain[200])
  })
  it('has no start for an empty domain, and starts at the first point for a short one', () => {
    expect(initialReplayTime([], undefined)).toBeNull()
    expect(initialReplayTime([5, 6], undefined)).toBe(5)
  })
})

describe('effectiveTime', () => {
  const domain = [100, 200, 300]
  it('is the last domain point at or before the stored time, never later', () => {
    expect(effectiveTime(domain, 200)).toBe(200)
    expect(effectiveTime(domain, 299)).toBe(200)
    expect(effectiveTime(domain, 9_999)).toBe(300)
  })
  it('keeps the stored time when the domain has no point at or before it', () => {
    expect(effectiveTime(domain, 50)).toBe(50)
    expect(effectiveTime([], 50)).toBe(50)
    expect(stepTime(domain, 50, 1)).toBe(100)
  })
})

describe('initialReplayTime with a long history', () => {
  const domain = Array.from({ length: 300 }, (_, i) => 1000 + i * 100)
  const iso = (seconds: number) => new Date(seconds * 1000).toISOString()
  const base = fixtureDetail(mtfScenarios()['4h'][0]!)
  const long = {
    ...base,
    history: [{ ...base.history[0]!, as_of: iso(domain[150]!) }],
    history_has_more: true,
  }
  it('starts when the count was created, not at the oldest snapshot returned', () => {
    const detail = {
      ...long,
      events: [{ ts: iso(domain[20]!), type: 'created' as const, payload: {} }],
    }
    expect(initialReplayTime(domain, detail)).toBe(domain[20])
  })
  it('uses the oldest snapshot returned when the created event is not', () => {
    expect(initialReplayTime(domain, { ...long, events: [] })).toBe(domain[150])
  })
})
