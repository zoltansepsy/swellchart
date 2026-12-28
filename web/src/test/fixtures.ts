import type { Me } from '@/features/auth/me'
import type { EventRow } from '@/features/live/events'
import type { Instrument } from '@/lib/market'
import { useCopilot } from '@/stores/copilot'
import { useJournalDrafts } from '@/stores/journalDrafts'
import { useLive } from '@/stores/live'
import { useMatchReview } from '@/stores/matchReview'
import { useUi } from '@/stores/ui'

const LAST_BAR = '2026-12-21T14:00:00Z'

function instrument(
  symbol: string,
  venue: string,
  kind: Instrument['kind'],
  tick_size: number,
  multiplier: number,
): Instrument {
  return {
    key: `${symbol}@${venue}-${kind}`,
    symbol,
    venue,
    kind,
    tick_size,
    multiplier,
    feed_status: 'live',
    last_bar_close: LAST_BAR,
    delay_seconds: null,
  }
}

/** The nine watched instruments in id order. Tick sizes are illustrative; #6's data is authoritative. */
export const instruments: Instrument[] = [
  instrument('BTCUSDT', 'binance', 'spot', 0.01, 1),
  instrument('BTCUSDT', 'bybit', 'perp', 0.1, 1),
  instrument('BTCUSD', 'bitstamp', 'spot', 1, 1),
  instrument('BTC', 'cme', 'continuous', 5, 5),
  instrument('MBT', 'cme', 'continuous', 5, 0.1),
  instrument('ES', 'cme', 'continuous', 0.25, 50),
  instrument('NQ', 'cme', 'continuous', 0.25, 20),
  instrument('GC', 'cme', 'continuous', 0.1, 100),
  instrument('CL', 'cme', 'continuous', 0.01, 1000),
]

export const STALE_LAST_BAR = '2026-12-21T13:58:00Z'

/** A copy of the instruments with the given feeds stale. */
export function withStale(keys: string[], list: Instrument[] = instruments): Instrument[] {
  return list.map((i) =>
    keys.includes(i.key) ? { ...i, feed_status: 'stale', last_bar_close: STALE_LAST_BAR } : i,
  )
}

/** A copy of the instruments whose data arrives late. */
export function withDelay(
  keys: string[],
  seconds = 28_800,
  list: Instrument[] = instruments,
): Instrument[] {
  return list.map((i) => (keys.includes(i.key) ? { ...i, delay_seconds: seconds } : i))
}

export const events: EventRow[] = [
  {
    id: 1,
    ts: '2026-12-21T13:40:00Z',
    type: 'scenario',
    ref_id: 'scn-1',
    user_id: null,
    payload: {
      instrument: 'BTCUSDT@binance-spot',
      tf: '1d',
      summary: 'BTCUSDT@binance-spot 1d: 3 new, 10 re-ranked, 2 dropped',
    },
  },
  {
    id: 2,
    ts: '2026-12-21T13:52:00Z',
    type: 'gap',
    ref_id: 'gap-1',
    user_id: null,
    payload: {
      instrument: 'BTC@cme-continuous',
      summary: 'BTC@cme-continuous: weekend gap up of 2026-12-18 62% filled, target 96,150.00',
    },
  },
  {
    id: 3,
    ts: '2026-12-21T13:58:00Z',
    type: 'plan',
    ref_id: 'plan-1',
    user_id: 'user-1',
    payload: { summary: 'New long plan on BTCUSDT perp' },
  },
  {
    id: 4,
    ts: '2026-12-21T13:59:00Z',
    type: 'health',
    ref_id: 'BTC@cme-continuous',
    user_id: null,
    payload: {
      kind: 'feed',
      instrument: 'BTC@cme-continuous',
      status: 'stale',
      last_bar_close: STALE_LAST_BAR,
      since: '2026-12-21T13:59:00Z',
    },
  },
]

export const member: Me = {
  user_id: 'user-1',
  email: 'trader@example.com',
  display_name: 'Trader',
  role: 'trader',
  must_change_password: false,
}

/** Back to a fresh app: default UI state, empty live store, nothing saved. */
export function resetStores() {
  localStorage.clear()
  useCopilot.getState().reset()
  sessionStorage.clear()
  useUi.setState(useUi.getInitialState(), true)
  useLive.getState().reset()
  useMatchReview.getState().close()
  useJournalDrafts.getState().reset()
}
