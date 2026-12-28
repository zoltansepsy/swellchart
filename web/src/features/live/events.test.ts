import { describe, expect, it } from 'vitest'

import {
  describeEvent,
  EVENT_INVALIDATES,
  EVENT_TYPES,
  eventHref,
  inTray,
  nextStep,
  isEventRow,
  parseHealth,
  type EventRow,
} from '@/features/live/events'
import { events } from '@/test/fixtures'

const row = (partial: Partial<EventRow>): EventRow => ({
  id: 1,
  ts: '2026-12-21T12:00:00Z',
  type: 'health',
  ref_id: null,
  user_id: null,
  payload: {},
  ...partial,
})

describe('isEventRow', () => {
  it('accepts a complete row', () => {
    for (const e of events) expect(isEventRow(e)).toBe(true)
  })
  it('rejects unknown types and malformed rows', () => {
    expect(isEventRow({ ...events[0], type: 'mystery' })).toBe(false)
    expect(isEventRow({ ...events[0], id: '1' })).toBe(false)
    expect(isEventRow({ ...events[0], payload: null })).toBe(false)
    expect(isEventRow({ ...events[0], payload: [] })).toBe(false)
    expect(isEventRow({ ...events[0], ref_id: 5 })).toBe(false)
    expect(isEventRow(null)).toBe(false)
    expect(isEventRow('x')).toBe(false)
  })
})

describe('account events', () => {
  it('refresh the account and are not listed in the tray', () => {
    expect(EVENT_INVALIDATES.account).toEqual([['account'], ['matches'], ['plans']])
    expect(inTray(row({ type: 'account' }))).toBe(false)
    expect(inTray(row({ type: 'alert' }))).toBe(true)
  })
})

describe('road map events', () => {
  const event = (kind: string) => row({ type: 'road_map', ref_id: '7', payload: { kind } })

  it('are read, refresh the road maps and leave a plain change out of the tray', () => {
    expect(isEventRow(event('reached'))).toBe(true)
    expect(EVENT_INVALIDATES.road_map).toEqual([['road-maps']])
    expect(inTray(event('reached'))).toBe(true)
    expect(inTray(event('changed'))).toBe(false)
  })
})

describe('trend filter events', () => {
  const event = row({
    type: 'trend_filter',
    ref_id: 'BTCUSD@bitstamp-spot',
    user_id: null,
    payload: { summary: 'Up (4 of 4) · size limit 62%, was 0%' },
  })

  it('are read, refresh the trend filter and show their summary in the tray', () => {
    expect(isEventRow(event)).toBe(true)
    expect(EVENT_INVALIDATES.trend_filter).toEqual([['trend-filter']])
    expect(inTray(event)).toBe(true)
    expect(describeEvent(event)).toEqual({
      title: 'Trend filter',
      detail: 'Up (4 of 4) · size limit 62%, was 0%',
    })
  })
})

describe('EVENT_INVALIDATES', () => {
  it('maps each type to its query roots', () => {
    expect(EVENT_INVALIDATES.scenario).toEqual([['scenarios'], ['analysis']])
    expect(EVENT_INVALIDATES.gap).toEqual([['gaps'], ['analysis']])
    expect(EVENT_INVALIDATES.plan).toEqual([['plans'], ['matches']])
    expect(EVENT_INVALIDATES.alert).toEqual([['alerts']])
    expect(EVENT_INVALIDATES.health).toEqual([['instruments']])
    // Not the roots: the curve and the estimate must not refetch with every progress event.
    expect(EVENT_INVALIDATES.backtest).toEqual([
      ['backtests', 'list'],
      ['backtests', 'run'],
      ['calibration', 'fits'],
    ])
    expect(Object.keys(EVENT_INVALIDATES).sort()).toEqual([...EVENT_TYPES].sort())
  })
})

describe('parseHealth', () => {
  const payload = {
    kind: 'feed',
    instrument: 'ES@cme-continuous',
    status: 'stale',
    last_bar_close: '2026-12-21T13:00:00Z',
    since: '2026-12-21T13:05:00Z',
  }
  it('reads a feed change', () => {
    expect(parseHealth(row({ payload }))).toEqual({
      instrument: 'ES@cme-continuous',
      status: 'stale',
      lastBarClose: '2026-12-21T13:00:00Z',
      since: '2026-12-21T13:05:00Z',
    })
    expect(parseHealth(row({ payload: { ...payload, status: 'live' } }))?.status).toBe('live')
  })
  it('falls back to ref_id for the instrument and to null for missing times', () => {
    const change = parseHealth(
      row({ ref_id: 'NQ@cme-continuous', payload: { kind: 'feed', status: 'live' } }),
    )
    expect(change).toEqual({
      instrument: 'NQ@cme-continuous',
      status: 'live',
      lastBarClose: null,
      since: null,
    })
  })
  it('ignores anything else', () => {
    expect(parseHealth(row({ payload: { ...payload, kind: 'queue' } }))).toBeNull()
    expect(parseHealth(row({ payload: { ...payload, status: 'weird' } }))).toBeNull()
    expect(parseHealth(row({ payload: { kind: 'feed', status: 'live' } }))).toBeNull()
    expect(parseHealth(row({ type: 'alert', payload }))).toBeNull()
  })
})

describe('describeEvent', () => {
  const nameFor = (key: string) => (key === 'BTC@cme-continuous' ? 'BTC · CME continuous' : key)
  it('prefers the payload summary', () => {
    expect(describeEvent(events[0]!)).toEqual({
      title: 'Wave count update',
      detail: 'BTCUSDT@binance-spot, 1 day wave counts: 3 new, 10 re-ranked, 2 dropped',
    })
  })
  it('titles health events and names the instrument', () => {
    expect(describeEvent(events[3]!, nameFor)).toEqual({
      title: 'Prices are not arriving',
      detail: 'BTC · CME continuous',
    })
    const live = row({ payload: { kind: 'feed', instrument: 'ES@x-spot', status: 'live' } })
    expect(describeEvent(live).title).toBe('Prices arrive again')
  })
  it('falls back to a known instrument, else nothing', () => {
    const known = row({ type: 'alert', payload: { instrument: 'BTC@cme-continuous' } })
    expect(describeEvent(known, nameFor)).toEqual({
      title: 'Alert',
      detail: 'BTC · CME continuous',
    })
    expect(describeEvent(row({ type: 'alert', ref_id: 'unknown' }), nameFor).detail).toBeNull()
  })
})

describe('describeEvent for plans', () => {
  it('names the change when the payload has no summary', () => {
    const row = {
      id: 9,
      ts: '2026-12-21T14:00:00Z',
      type: 'plan' as const,
      ref_id: '101',
      user_id: 'u',
      payload: { kind: 'armed', side: 'short', timeframe: '4h', instrument: 'x' },
    }
    expect(describeEvent(row)).toEqual({
      title: 'Trade plan',
      detail: 'x: Short plan armed: entry reached on 4h',
    })
  })
})

describe('wave count events', () => {
  it('name the market, say wave count and what to do', () => {
    const event = row({
      type: 'scenario',
      payload: {
        instrument: 'BTCUSDT@binance-spot',
        tf: '1d',
        summary: 'BTCUSDT@binance-spot 1d: count invalidated (wave 4 overlaps wave 1)',
      },
    })
    expect(describeEvent(event, () => 'BTCUSDT').detail).toBe(
      'BTCUSDT, 1 day: wave count invalid (wave 4 overlaps wave 1)',
    )
    // Only a row that leads somewhere says to press it.
    expect(nextStep({ ...event, ref_id: 'count-1' })).toBe('Press to see the count.')
    expect(nextStep({ ...event, ref_id: null })).toBeNull()
  })
})

describe('describeEvent for gaps', () => {
  const at = '2026-12-01T02:11:00Z'
  const summary = 'BTC@cme-continuous: weekend gap up of 2026-11-27 filled at 90,000.00 (BTCZ2026)'
  const gap = (payload: Record<string, unknown>): EventRow => ({
    id: 20,
    ts: '2026-12-01T10:11:00Z',
    type: 'gap',
    ref_id: '3',
    user_id: null,
    payload: { summary, ...payload },
  })

  it.each([
    ['filled', 'filled_at', 'Filled'],
    ['partial', 'entered_at', 'Entered'],
    ['formed', 'formed_at', 'Formed'],
  ])('says when a %s gap happened', (action, field, verb) => {
    const detail = describeEvent(gap({ action, [field]: at })).detail
    expect(detail).toContain(`(BTCZ2026). ${verb} `)
    expect(detail).toMatch(/ 1 Dec \d\d:11\.$/)
  })

  it('adds nothing without a time or for another change', () => {
    expect(describeEvent(gap({ action: 'filled' })).detail).toBe(summary)
    expect(describeEvent(gap({ action: 'filled', filled_at: 'soon' })).detail).toBe(summary)
    expect(describeEvent(gap({ action: 'revised', formed_at: at })).detail).toBe(summary)
  })
})

describe('backtest events in the tray', () => {
  const event = (payload: Record<string, unknown>) =>
    row({ type: 'backtest', ref_id: '7', payload })

  it('lists only the end of a run or a fit', () => {
    for (const kind of ['queued', 'started', 'progress', 'chunk']) {
      expect(inTray(event({ kind }))).toBe(false)
    }
    expect(inTray(event({ kind: 'succeeded' }))).toBe(true)
    expect(inTray(row({ type: 'gap' }))).toBe(true)
  })

  it('words it and leads to its page', () => {
    const done = event({ kind: 'succeeded' })
    expect(describeEvent(done)).toEqual({ title: 'Backtest', detail: 'Backtest #7 finished' })
    expect(eventHref(done)).toBe('/backtests/7')
    expect(eventHref(row({ type: 'gap' }))).toBeNull()
  })
})

describe('which market, and what next', () => {
  const nameFor = (key: string) =>
    ({
      'BTCUSDT@binance-spot': 'BTCUSDT · Binance spot',
      'BTCUSDT@bybit-perp': 'BTCUSDT · Bybit perp',
    })[key] ?? key

  it.each([
    ['BTCUSDT@binance-spot', 'BTCUSDT · Binance spot'],
    ['BTCUSDT@bybit-perp', 'BTCUSDT · Bybit perp'],
  ])('tells %s apart in feed, plan, gap and count events', (key, name) => {
    const feed = row({ ref_id: key, payload: { kind: 'feed', instrument: key, status: 'stale' } })
    expect(describeEvent(feed, nameFor).detail).toBe(name)
    const plan = row({
      type: 'plan',
      payload: { instrument: key, kind: 'armed', side: 'long', timeframe: '4h' },
    })
    expect(describeEvent(plan, nameFor).detail).toBe(
      `${name}: Long plan armed: entry reached on 4h`,
    )
    const gap = row({
      type: 'gap',
      payload: { instrument: key, summary: 'CME gap 96,150 is 62% filled' },
    })
    expect(describeEvent(gap, nameFor).detail).toBe(`${name}: CME gap 96,150 is 62% filled`)
    const count = row({
      type: 'scenario',
      payload: { instrument: key, tf: '4h', summary: `${key} 4h: target zone reached` },
    })
    expect(describeEvent(count, nameFor).detail).toBe(`${name}, 4h: target zone reached`)
  })

  it.each([
    ['gap', '3', { action: 'partial' }, 'Press to see the gap.'],
    ['gap', '3', { action: 'removed' }, null],
    ['gap', null, {}, null],
    ['plan', '101', {}, 'Press to check the plan.'],
    [
      'health',
      null,
      { kind: 'feed', instrument: 'x', status: 'stale' },
      'Check the price at your exchange before you act.',
    ],
    ['health', null, { kind: 'feed', instrument: 'x', status: 'live' }, null],
    ['trend_filter', null, {}, null],
  ] as const)('says what next for a %s event (%s, %j)', (type, ref_id, payload, next) => {
    expect(nextStep(row({ type, ref_id, payload }))).toBe(next)
  })
})
