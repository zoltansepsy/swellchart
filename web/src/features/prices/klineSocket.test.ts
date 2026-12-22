import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Bar } from '@/features/chart/candles'
import {
  HIDDEN_CLOSE_MS,
  WATCHDOG_MS,
  openKlineStream,
  type KlineStreamOptions,
  type StreamStatus,
  type WebSocketLike,
} from '@/features/prices/klineSocket'
import { binanceSpot, bybitLinear, type LiveKline } from '@/features/prices/sources'

class FakeSocket implements WebSocketLike {
  static instances: FakeSocket[] = []
  onopen: WebSocketLike['onopen'] = null
  onmessage: WebSocketLike['onmessage'] = null
  onclose: WebSocketLike['onclose'] = null
  onerror: WebSocketLike['onerror'] = null
  sent: string[] = []
  closed = false
  readonly url: string
  constructor(url: string) {
    this.url = url
    FakeSocket.instances.push(this)
  }
  send(data: string) {
    this.sent.push(data)
  }
  close() {
    this.closed = true
  }
  open() {
    this.onopen?.({})
  }
  emit(value: unknown) {
    this.onmessage?.({ data: typeof value === 'string' ? value : JSON.stringify(value) })
  }
  drop() {
    this.onclose?.({})
  }
}

const bar: Bar = {
  time: 1 as never,
  open: 1,
  high: 2,
  low: 0.5,
  close: 1.5,
  volume: 1,
  spike: false,
}
const parse = (d: unknown): LiveKline | null =>
  d && typeof d === 'object' && 'ok' in d ? { bar, closed: false } : null

function setup(
  extra: Partial<KlineStreamOptions> = {},
  visibility: DocumentVisibilityState = 'visible',
) {
  FakeSocket.instances = []
  const statuses: StreamStatus[] = []
  const klines: LiveKline[] = []
  const onResume = vi.fn()
  const listeners = new Map<string, () => void>()
  const target = {
    addEventListener: vi.fn((t: string, fn: () => void) => listeners.set(`w:${t}`, fn)),
    removeEventListener: vi.fn(),
  }
  const doc = {
    addEventListener: vi.fn((t: string, fn: () => void) => listeners.set(`d:${t}`, fn)),
    removeEventListener: vi.fn(),
    visibilityState: visibility,
  }
  const close = openKlineStream({
    url: 'wss://example.test/ws',
    parse,
    onKline: (k) => klines.push(k),
    onStatus: (s) => statuses.push(s),
    onResume,
    deps: { WebSocket: FakeSocket, random: () => 0.5, target, doc },
    ...extra,
  })
  return {
    close,
    statuses,
    klines,
    onResume,
    target,
    doc,
    listeners,
    sock: (n = 0) => FakeSocket.instances[n]!,
    hide: () => {
      doc.visibilityState = 'hidden'
      listeners.get('d:visibilitychange')!()
    },
    show: () => {
      doc.visibilityState = 'visible'
      listeners.get('d:visibilitychange')!()
    },
  }
}

/** Advances time in 10 s steps with a message at each, so the 30 s watchdog stays quiet. */
function runWithMessages(ws: FakeSocket, ms: number, message: unknown = { ok: 1 }) {
  for (let left = ms; left > 0; left -= 10_000) {
    vi.advanceTimersByTime(Math.min(10_000, left))
    ws.emit(message)
  }
}

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

describe('openKlineStream', () => {
  it('opens the URL, is connecting, then live at the first message', () => {
    const t = setup()
    expect(t.sock().url).toBe('wss://example.test/ws')
    expect(t.statuses).toEqual(['connecting'])
    t.sock().open()
    expect(t.statuses).toEqual(['connecting'])
    t.sock().emit({ ok: 1 })
    expect(t.statuses).toEqual(['connecting', 'live'])
    expect(t.klines).toHaveLength(1)
    t.close()
  })

  it('ignores malformed and rejected messages', () => {
    const t = setup()
    t.sock().open()
    t.sock().emit('not json {')
    t.sock().emit({ other: 1 })
    expect(t.klines).toHaveLength(0)
    expect(t.statuses).toEqual(['connecting'])
    t.close()
  })

  it('backs off 750, 1500, 3000 ms and caps at 30 s; attempts reset after a message', () => {
    const t = setup()
    const drop = (n: number) => {
      t.sock(n).drop()
      expect(t.statuses.at(-1)).toBe('reconnecting')
    }
    drop(0)
    vi.advanceTimersByTime(749)
    expect(FakeSocket.instances).toHaveLength(1)
    vi.advanceTimersByTime(1)
    expect(FakeSocket.instances).toHaveLength(2)
    drop(1)
    vi.advanceTimersByTime(1499)
    expect(FakeSocket.instances).toHaveLength(2)
    vi.advanceTimersByTime(1)
    expect(FakeSocket.instances).toHaveLength(3)
    drop(2)
    vi.advanceTimersByTime(3000)
    expect(FakeSocket.instances).toHaveLength(4)
    // Many failures: the delay is capped at 30 s (22.5 s to 30 s with random 0.5 → 22.5 s).
    for (let n = 3; n < 12; n++) {
      t.sock(n).drop()
      vi.advanceTimersByTime(22_500)
    }
    const count = FakeSocket.instances.length
    t.sock(count - 1).drop()
    vi.advanceTimersByTime(22_499)
    expect(FakeSocket.instances).toHaveLength(count)
    vi.advanceTimersByTime(1)
    expect(FakeSocket.instances).toHaveLength(count + 1)
    // A message resets the attempts: the next drop waits 750 ms again.
    t.sock(count).open()
    t.sock(count).emit({ ok: 1 })
    t.sock(count).drop()
    vi.advanceTimersByTime(750)
    expect(FakeSocket.instances).toHaveLength(count + 2)
    t.close()
  })

  it('runs onResume at the first message of later connections only', () => {
    const t = setup()
    t.sock(0).open()
    t.sock(0).emit({ ok: 1 })
    t.sock(0).emit({ ok: 1 })
    expect(t.onResume).not.toHaveBeenCalled()
    t.sock(0).drop()
    vi.advanceTimersByTime(750)
    t.sock(1).open()
    t.sock(1).emit({ ok: 1 })
    t.sock(1).emit({ ok: 1 })
    expect(t.onResume).toHaveBeenCalledTimes(1)
    t.close()
  })

  it('reconnects after 30 s without a message', () => {
    const t = setup()
    t.sock().open()
    t.sock().emit({ ok: 1 })
    vi.advanceTimersByTime(WATCHDOG_MS - 1)
    expect(t.statuses.at(-1)).toBe('live')
    vi.advanceTimersByTime(1)
    expect(t.statuses.at(-1)).toBe('reconnecting')
    expect(t.sock().closed).toBe(true)
    vi.advanceTimersByTime(750)
    expect(FakeSocket.instances).toHaveLength(2)
    t.close()
  })

  it('closes after 60 s hidden (paused) and reopens at once when visible', () => {
    const t = setup()
    t.sock().open()
    t.sock().emit({ ok: 1 })
    t.hide()
    runWithMessages(t.sock(), HIDDEN_CLOSE_MS - 1)
    expect(t.statuses.at(-1)).toBe('live')
    vi.advanceTimersByTime(1)
    expect(t.statuses.at(-1)).toBe('paused')
    expect(t.sock().closed).toBe(true)
    expect(vi.getTimerCount()).toBe(0)
    t.show()
    expect(FakeSocket.instances).toHaveLength(2)
    expect(t.statuses.at(-1)).toBe('connecting')
    t.close()
  })

  it('pauses a stream that was opened in a hidden tab', () => {
    const t = setup({}, 'hidden')
    t.sock().open()
    runWithMessages(t.sock(), HIDDEN_CLOSE_MS - 1)
    expect(t.statuses.at(-1)).toBe('live')
    vi.advanceTimersByTime(1)
    expect(t.statuses.at(-1)).toBe('paused')
    expect(t.sock().closed).toBe(true)
    t.show()
    expect(FakeSocket.instances).toHaveLength(2)
    t.close()
  })

  it('keeps the socket when the tab shows again before 60 s', () => {
    const t = setup()
    t.sock().open()
    t.sock().emit({ ok: 1 })
    t.hide()
    runWithMessages(t.sock(), 30_000)
    t.show()
    runWithMessages(t.sock(), HIDDEN_CLOSE_MS)
    expect(t.statuses.at(-1)).toBe('live')
    expect(FakeSocket.instances).toHaveLength(1)
    t.close()
  })

  it('reconnects at once when the browser comes back online and the stream is not live', () => {
    const t = setup()
    t.sock(0).drop()
    t.sock(0).drop()
    t.listeners.get('w:online')!()
    expect(FakeSocket.instances).toHaveLength(2)
    t.sock(1).open()
    t.sock(1).emit({ ok: 1 })
    t.listeners.get('w:online')!()
    expect(FakeSocket.instances).toHaveLength(2)
    t.close()
  })

  it('leaves no timers, closes the socket and stops callbacks on close', () => {
    const t = setup()
    t.sock().open()
    t.sock().emit({ ok: 1 })
    const ws = t.sock()
    t.close()
    t.close()
    expect(ws.closed).toBe(true)
    expect(vi.getTimerCount()).toBe(0)
    ws.emit({ ok: 1 })
    expect(t.klines).toHaveLength(1)
    expect(t.target.removeEventListener).toHaveBeenCalledTimes(1)
    expect(t.doc.removeEventListener).toHaveBeenCalledTimes(1)
  })

  it('leaves no timers when closed while reconnecting or hidden', () => {
    const a = setup()
    a.sock().drop()
    a.close()
    expect(vi.getTimerCount()).toBe(0)
    const b = setup()
    b.hide()
    b.close()
    expect(vi.getTimerCount()).toBe(0)
  })
})

describe('subscribe message and heartbeat (Bybit)', () => {
  const bybit = (extra: Partial<KlineStreamOptions> = {}) =>
    setup({
      url: bybitLinear.url('BTCUSDT', '1h'),
      subscribe: bybitLinear.subscribe!('BTCUSDT', '1h'),
      heartbeat: bybitLinear.heartbeat,
      parse: (d) => bybitLinear.parse(d, '1h', 'BTCUSDT'),
      ...extra,
    })

  it('sends the subscribe message when the socket opens, not before', () => {
    const t = bybit()
    expect(t.sock().url).toBe('wss://stream.bybit.com/v5/public/linear')
    expect(t.sock().sent).toEqual([])
    t.sock().open()
    expect(t.sock().sent.map((m) => JSON.parse(m))).toEqual([
      { op: 'subscribe', args: ['kline.60.BTCUSDT'] },
    ])
    t.close()
  })

  it('pings every 20 seconds while open, and not after a drop', () => {
    const t = bybit()
    t.sock().open()
    const message = {
      topic: 'kline.60.BTCUSDT',
      data: [{ start: 1, open: '1', high: '1', low: '1', close: '1', volume: '1', confirm: false }],
    }
    t.sock().emit(message)
    runWithMessages(t.sock(), 19_000, message)
    expect(t.sock().sent).toHaveLength(1)
    vi.advanceTimersByTime(1_000)
    t.sock().emit(message)
    expect(t.sock().sent.map((m) => JSON.parse(m).op)).toEqual(['subscribe', 'ping'])
    runWithMessages(t.sock(), 40_000, message)
    expect(t.sock().sent.filter((m) => JSON.parse(m).op === 'ping')).toHaveLength(3)
    const first = t.sock()
    first.drop()
    vi.advanceTimersByTime(40_000)
    expect(first.sent.filter((m) => JSON.parse(m).op === 'ping')).toHaveLength(3)
    t.close()
  })

  it('does not count acks and pongs as stream data', () => {
    const t = bybit()
    t.sock().open()
    t.sock().emit({ success: true, op: 'subscribe', conn_id: 'x' })
    t.sock().emit({ success: true, ret_msg: 'pong', op: 'ping' })
    expect(t.statuses).toEqual(['connecting'])
    expect(t.klines).toHaveLength(0)
    t.close()
  })

  it('leaves no timers after close, including the heartbeat', () => {
    const t = bybit()
    t.sock().open()
    expect(vi.getTimerCount()).toBeGreaterThan(0)
    t.close()
    expect(vi.getTimerCount()).toBe(0)
  })
})

describe('with the Binance source', () => {
  it('needs no subscribe message', () => {
    const t = setup({ url: binanceSpot.url('BTCUSDT', '1d') })
    t.sock().open()
    expect(t.sock().sent).toEqual([])
    t.close()
  })
})
