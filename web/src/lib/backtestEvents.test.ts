import { describe, expect, it } from 'vitest'

import { backtestEventHref, describeBacktestEvent, isTrayBacktestEvent } from '@/lib/backtestEvents'

describe('backtest events', () => {
  it.each([
    [{ kind: 'succeeded' }, '7', 'Backtest #7 finished', '/backtests/7'],
    [{ kind: 'failed' }, '7', 'Backtest #7 failed', '/backtests/7'],
    [{ kind: 'cancelled' }, '7', 'Backtest #7 was cancelled', '/backtests/7'],
    [
      { kind: 'fit', fit_id: 3, status: 'succeeded' },
      '7',
      'Calibration fit #3 finished',
      '/backtests/calibration/3',
    ],
    [
      { kind: 'fit', fit_id: 3, status: 'failed' },
      '7',
      'Calibration fit #3 failed',
      '/backtests/calibration/3',
    ],
  ])('words and links %o', (payload, ref, text, href) => {
    expect(describeBacktestEvent(payload, ref)).toBe(text)
    expect(backtestEventHref(payload, ref)).toBe(href)
    expect(isTrayBacktestEvent(payload)).toBe(true)
  })

  it.each([
    { kind: 'queued' },
    { kind: 'started' },
    { kind: 'progress' },
    { kind: 'chunk' },
    { kind: 'fit', fit_id: 3, status: 'queued' },
    { kind: 'fit', fit_id: 3, status: 'running' },
    { kind: 'mystery' },
    {},
  ])('says nothing of %o', (payload) => {
    expect(isTrayBacktestEvent(payload)).toBe(false)
    expect(describeBacktestEvent(payload, '7')).toBeNull()
    expect(backtestEventHref(payload, '7')).toBeNull()
  })

  it('says nothing without an id', () => {
    expect(describeBacktestEvent({ kind: 'failed' }, null)).toBeNull()
    expect(backtestEventHref({ kind: 'fit', status: 'failed' }, '7')).toBeNull()
  })
})
