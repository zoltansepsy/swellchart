import { AlertTriangle } from 'lucide-react'
import { useMemo, useRef, type KeyboardEvent, type PointerEvent } from 'react'

import { withTail } from '@/features/chart/candles'
import { useCandles } from '@/features/chart/useCandles'
import { conflictPartners } from '@/features/mtf/conflicts'
import { effectiveTime, replayDomain } from '@/features/mtf/replay/domain'
import { replayActiveFor, useReplay } from '@/features/mtf/replay/replayStore'
import { swipeDirection, type SwipePoint } from '@/features/mtf/swipe'
import { useAnalysisSummary, usableAt } from '@/features/mtf/summary'
import { adjacentTimeframe } from '@/features/mtf/timeframes'
import { DIRECTION_ARROW } from '@/features/scenarios/format'
import type { Timeframe } from '@/lib/contract'
import { cn } from '@/lib/utils'
import { TIMEFRAMES, useUi } from '@/stores/ui'

/**
 * The phone's timeframe strip above the chart: the five timeframes, each with its next move and a
 * conflict marker. Tap it, swipe it (left for the next higher timeframe), or use the arrow keys.
 * The chart keeps its own pan and pinch.
 */
export function TimeframeSwiper({ instrument }: { instrument: string }) {
  const timeframe = useUi((s) => s.timeframe)
  const setTimeframe = useUi((s) => s.setTimeframe)
  const showScenarios = useUi((s) => s.showScenarios)
  const replayActive = useReplay(replayActiveFor(instrument))
  const stored = useReplay((s) => (replayActive ? s.time : null))
  const now = useReplay((s) => s.now)
  // The chart's replay time: a phone steps on the timeframe it shows (the chart's cached bars).
  const candles = useCandles(replayActive ? instrument : null, timeframe, { live: false })
  const domain = useMemo(
    () =>
      now === null ? [] : replayDomain(withTail(candles.history, candles.recent), timeframe, now),
    [candles.history, candles.recent, timeframe, now],
  )
  const time = stored === null ? null : effectiveTime(domain, stored)
  const query = useAnalysisSummary(instrument, {
    asOf: time,
    focus: null,
    focusTf: null,
    enabled: showScenarios && (!replayActive || time !== null),
  })
  const summary = showScenarios ? usableAt(query.data, time) : null

  const down = useRef<SwipePoint | null>(null)
  const swiped = useRef(false)
  const refs = useRef(new Map<Timeframe, HTMLButtonElement>())

  const go = (tf: Timeframe | null) => {
    if (!tf) return
    setTimeframe(tf)
    refs.current.get(tf)?.focus()
  }
  const onPointerDown = (e: PointerEvent) => {
    swiped.current = false
    down.current = { x: e.clientX, y: e.clientY, t: e.timeStamp }
  }
  const onPointerUp = (e: PointerEvent) => {
    const start = down.current
    down.current = null
    if (!start) return
    const dir = swipeDirection(start, { x: e.clientX, y: e.clientY, t: e.timeStamp })
    if (dir === 0) return
    swiped.current = true
    const next = adjacentTimeframe(timeframe, dir)
    if (next) setTimeframe(next)
  }
  const onKeyDown = (e: KeyboardEvent) => {
    const keys: Record<string, Timeframe | null> = {
      ArrowRight: adjacentTimeframe(timeframe, 1),
      ArrowLeft: adjacentTimeframe(timeframe, -1),
      Home: TIMEFRAMES[0]!,
      End: TIMEFRAMES[TIMEFRAMES.length - 1]!,
    }
    if (!(e.key in keys)) return
    e.preventDefault()
    go(keys[e.key] ?? null)
  }

  return (
    <div
      role="radiogroup"
      aria-label="Timeframe"
      className="flex h-11 shrink-0 touch-pan-y border-b bg-background"
      onPointerDown={onPointerDown}
      onPointerUp={onPointerUp}
      onKeyDown={onKeyDown}
    >
      {TIMEFRAMES.map((tf) => {
        const frame = summary?.timeframes.find((t) => t.timeframe === tf)
        const move = frame?.next_move ?? null
        const partners = summary ? conflictPartners(summary.conflicts, tf) : []
        const label = [
          tf,
          move ? `next move ${move}` : null,
          partners.length > 0 ? `conflicts with ${partners.join(' and ')}` : null,
        ]
          .filter(Boolean)
          .join(', ')
        const checked = tf === timeframe
        return (
          <button
            key={tf}
            ref={(el) => {
              if (el) refs.current.set(tf, el)
              else refs.current.delete(tf)
            }}
            type="button"
            role="radio"
            aria-checked={checked}
            aria-label={label}
            tabIndex={checked ? 0 : -1}
            onClick={() => {
              if (swiped.current) swiped.current = false
              else setTimeframe(tf)
            }}
            className={cn(
              'flex min-w-0 flex-1 items-center justify-center gap-1 text-sm focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none focus-visible:ring-inset',
              checked ? 'bg-accent font-medium text-accent-foreground' : 'text-muted-foreground',
            )}
          >
            {tf}
            {move && <span aria-hidden>{DIRECTION_ARROW[move]}</span>}
            {partners.length > 0 && <AlertTriangle className="size-3.5 text-warning" aria-hidden />}
          </button>
        )
      })}
    </div>
  )
}
