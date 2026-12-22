import { useEffect, useMemo, useState } from 'react'

import { MAX_LOADED_BARS, withTail } from '@/features/chart/candles'
import { useCandles, type CandlesState } from '@/features/chart/useCandles'
import { cutIndex } from '@/features/mtf/replay/domain'
import { REPLAY_MARGIN, nextReplayView, type ReplayView } from '@/features/mtf/replay/replayFeed'
import type { Timeframe } from '@/lib/contract'

const noop = () => {}

/**
 * One chart's candles cut at a replay time: only bars that closed at or before `t`. With `t` null
 * this is `useCandles` unchanged. A higher timeframe's bar still forming at `t` is left out (its
 * stored OHLC includes later prices). Older pages load while fewer than 500 bars lie before `t`.
 */
export function useReplayCandles(
  instrument: string | null,
  tf: Timeframe,
  t: number | null,
  { live }: { live: boolean },
): CandlesState {
  const base = useCandles(instrument, tf, { live })
  const replaying = t !== null
  const source = useMemo(
    () => (replaying ? withTail(base.history, base.recent) : null),
    [replaying, base.history, base.recent],
  )
  const cut = source && t !== null ? cutIndex(source, tf, t) : 0

  // The view follows the previous one (appending needs it): state derived during render. The
  // function is idempotent, so the re-render this triggers settles at once.
  const [prev, setPrev] = useState<ReplayView | null>(null)
  const view = source === null ? null : nextReplayView(prev, source, cut)
  if (view !== prev) setPrev(view)

  const { hasOlder, loadingOlder, loadOlder } = base
  const total = source?.length ?? 0
  useEffect(() => {
    if (source === null || cut >= REPLAY_MARGIN || !hasOlder || loadingOlder) return
    if (total >= MAX_LOADED_BARS) return
    loadOlder()
  }, [source, cut, hasOlder, loadingOlder, loadOlder, total])

  return useMemo(() => {
    if (view === null) return base
    const waiting = cut === 0 && (hasOlder || loadingOlder)
    return {
      ...base,
      key: `${base.key}|replay`,
      history: view.history,
      recent: view.recent,
      hasOlder: false,
      loadOlder: noop,
      status: waiting && base.status === 'success' ? 'pending' : base.status,
    }
  }, [base, view, cut, hasOlder, loadingOlder])
}
