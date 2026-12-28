import type { IRange, Logical, Time, UTCTimestamp } from 'lightweight-charts'
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'

import { useLayout } from '@/app/layout'
import { MAX_LOADED_BARS, TF_SECONDS } from '@/features/chart/candles'
import { CLICK_ORDER, useClickTarget } from '@/features/chart/clickTarget'
import { useCardClose } from '@/features/chart/overlays/cardClose'
import {
  useChart,
  useCloseOnPan,
  useSeriesPrimitive,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import { useMarks, type MarkSource } from '@/features/chart/overlays/marks'
import { onUserMove } from '@/features/chart/overlays/userMove'
import { revealBand } from '@/features/gaps/chart/reveal'
import { useGapNotice } from '@/features/gaps/notice'
import { isBitcoin } from '@/features/instruments/instruments'
import { useSpanMoves, type Span } from '@/features/news/moves/api'
import {
  groupId,
  markName,
  movesSummary,
  moveSpots,
  spanOf,
  toMarks,
} from '@/features/news/moves/chart/marks'
import { MovesCard } from '@/features/news/moves/chart/MovesCard'
import { MovesPrimitive } from '@/features/news/moves/chart/MovesPrimitive'
import { useMoveFocus } from '@/features/news/moves/focus'
import type { PriceMove } from '@/lib/moves'

const CARD_WIDTH = 360

interface Open {
  /** As they were when opened: a later answer may hold newer ones, or not reach them any more. */
  moves: PriceMove[]
  one: number | null
  /** What the card stands beside: the mark's name and its candle. */
  beside: { left: number; right: number }
  /** Opened by key or from a screen: the card takes the focus. */
  keyboard: boolean
  /** When it was opened: what "today" is while the span has no answer. */
  at: string
  note?: string
}

const NO_CANDLE = 'The chart has no candle for the time of this move, so it is not marked.'

/** The times in view, told only when they leave their wide steps. */
function useShownSpan(): Span | null {
  const { chart, controller, store, timeframe } = useChart()
  const [span, setSpan] = useState<Span | null>(null)
  useEffect(() => {
    const update = () => {
      const range = chart.timeScale().getVisibleLogicalRange()
      if (!range) return
      const next = spanOf(controller.loadedBars, range, timeframe)
      setSpan((was) => (was?.since === next?.since && was?.until === next?.until ? was : next))
    }
    update()
    chart.timeScale().subscribeVisibleLogicalRangeChange(update)
    // Bars that arrive without moving the view.
    const stop = store.subscribe((state, prev) => {
      if (state.stats?.firstTime !== prev.stats?.firstTime || state.dataKey !== prev.dataKey)
        update()
    })
    return () => {
      chart.timeScale().unsubscribeVisibleLogicalRangeChange(update)
      stop()
    }
  }, [chart, controller, store, timeframe])
  return span
}

function MovesOverlay({ instrument }: { instrument: string }) {
  const { chart, candles, controller, store, timeframe } = useChart()
  const phone = useLayout().mode === 'phone'
  const query = useSpanMoves(useShownSpan())
  const data = query.data
  // The same list while an answer holds the same moves, whatever its time of asking.
  const list = data?.moves
  const primitive = useSeriesPrimitive(
    useMemo(() => new MovesPrimitive(controller, timeframe), [controller, timeframe]),
  )
  useEffect(() => {
    const stop = primitive.listen((groups) => {
      controller.labels.setSpots(
        'moves',
        moveSpots(groups, {
          x: (bar) => controller.logicalToX(bar as Logical),
          candle: (index) => {
            const bar = controller.loadedBars[index]
            if (!bar) return null
            const high = candles.priceToCoordinate(bar.high)
            const low = candles.priceToCoordinate(bar.low)
            return high === null || low === null ? null : { high, low }
          },
          size: () => chart.paneSize(0),
          phone,
        }),
      )
    })
    primitive.setMarks(toMarks(list ?? []))
    return () => {
      stop()
      controller.labels.setSpots('moves', [])
    }
  }, [primitive, list, controller, candles, chart, phone])
  useSummaryLine(
    'moves',
    movesSummary(
      data?.moves ?? null,
      data?.more ?? false,
      query.isError,
      new Date(data?.as_of ?? 0),
    ),
  )

  const [open, setOpen] = useState<Open | null>(null)
  const holder = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const close = useCallback(() => {
    // The keyboard must not be left in a card that is gone.
    if (holder.current?.contains(document.activeElement)) button.current?.focus()
    setOpen(null)
  }, [])
  // A sheet closes itself, and a press on it is outside the chart's own tree.
  useCardClose(holder, open !== null && !phone, close)
  useCloseOnPan(close)

  const xOf = useCallback((bar: number) => controller.logicalToX(bar as Logical) ?? 0, [controller])
  /** Without a name on the chart (no room, or not placed yet): room for a centred one. */
  const besideOf = useCallback(
    (bar: number | null, id: string | null) => {
      const x = bar === null ? 0 : xOf(bar)
      const box = id === null ? null : controller.labels.spotBox(id)
      return box
        ? { left: Math.min(x, box.x), right: Math.max(x, box.x + box.w) }
        : { left: x - 64, right: x + 64 }
    },
    [controller, xOf],
  )
  const openGroup = useCallback(
    (id: string, keyboard: boolean) => {
      const group = primitive.groupOf(id)
      setOpen(
        group && {
          moves: group.marks.map((m) => m.move),
          one: null,
          beside: besideOf(group.bar, id),
          keyboard,
          at: new Date().toISOString(),
        },
      )
    },
    [primitive, besideOf],
  )

  const source = useMemo<MarkSource>(
    () => ({
      group: 'Other',
      ownCard: true,
      card: (id) => {
        const group = primitive.groupOf(id)
        return group && { name: markName(group, new Date()), term: 'sudden-move', lines: [] }
      },
      list: () => primitive.inView().map((g) => ({ id: groupId(g), price: null })),
      select: (id) => openGroup(id, true),
    }),
    [primitive, openGroup],
  )
  useMarks('moves', source)

  useClickTarget({
    order: CLICK_ORDER.moves,
    touchHit: (x, y, reach) => controller.labels.hitTest(x, y, 'moves', reach),
    onClick: (id) => {
      if (id?.startsWith('move:')) openGroup(id, false)
      else setOpen(null)
    },
  })

  // "Show on chart": to the move once, loading older candles a page at a time, then its card.
  const focus = useMoveFocus((s) => s.move)
  /** Outlives the effect below, which ends when the focus is cleared. */
  const cardFrame = useRef(0)
  useEffect(() => () => cancelAnimationFrame(cardFrame.current), [])
  /** Where the user was before older pages were loaded for the move. */
  const origin = useRef<{ move: PriceMove; range: IRange<Time> | null; jumped: boolean }>(null)
  useEffect(() => {
    if (!focus) return
    const { set } = useMoveFocus.getState()
    if (focus.instrument !== instrument || timeframe !== '15m') return set(null)
    const ended = Date.parse(focus.ended_at) / 1000 - 1
    let frame = 0
    const attempt = () => {
      const state = store.getState()
      if (!state.ready || state.dataKey !== `${instrument}|${timeframe}` || !state.latest) return
      if (origin.current?.move !== focus) {
        const range = chart.timeScale().getVisibleRange()
        origin.current = { move: focus, range, jumped: false }
      }
      const reachable = ended >= state.latest.bar.time - MAX_LOADED_BARS * TF_SECONDS[timeframe]
      const result = revealBand(
        chart,
        candles,
        { from: ended as UTCTimestamp },
        reachable && controller.canLoadOlder,
      )
      if (result === 'older') {
        origin.current.jumped = true
        return
      }
      set(null)
      if (result === 'unreachable') {
        const { range, jumped } = origin.current
        if (jumped && range) chart.timeScale().setVisibleRange(range)
        useGapNotice.getState().set('This move is older than the candles this chart can load.')
        return
      }
      // A frame later: the mark's place after the scroll.
      cardFrame.current = requestAnimationFrame(() => {
        const newest = store.getState().latest?.bar.time
        const missing = primitive.barAt(ended) === null && newest !== undefined && newest > ended
        const group = primitive.inView().find((g) => g.marks.some((m) => m.move.id === focus.id))
        setOpen({
          moves: [focus],
          one: null,
          beside: besideOf(primitive.barAt(ended), group ? groupId(group) : null),
          keyboard: true,
          at: new Date().toISOString(),
          note: missing ? NO_CANDLE : undefined,
        })
      })
    }
    // A frame later: the chart applies its first view of new data in its own frame.
    const schedule = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(attempt)
    }
    schedule()
    const unsubscribe = store.subscribe((state, prev) => {
      if (state.stats?.firstTime !== prev.stats?.firstTime || state.ready !== prev.ready) schedule()
    })
    const stop = onUserMove(chart, () => set(null))
    return () => {
      cancelAnimationFrame(frame)
      unsubscribe()
      stop()
    }
  }, [focus, instrument, timeframe, store, chart, candles, controller, primitive, besideOf])

  const style = (beside: Open['beside']): CSSProperties => {
    const box = chart.chartElement()
    const width = Math.min(CARD_WIDTH, box.clientWidth - 16)
    const height = chart.paneSize(0).height
    // Right of the mark where there is room, else left of it.
    const right = beside.right + 8
    const left = right + width <= box.clientWidth - 8 ? right : beside.left - 8 - width
    return { width, left: Math.max(8, left), top: 8, maxHeight: height - 16 }
  }

  const fresh = (move: PriceMove) => data?.moves.find((m) => m.id === move.id) ?? move
  const moves = open?.moves.map(fresh) ?? []
  return (
    <div ref={holder}>
      {data && data.moves.length > 0 && (
        // For the keyboard, which cannot point at a mark: seen while it has the focus.
        <button
          ref={button}
          type="button"
          className="sr-only z-20 rounded-md border bg-popover text-xs text-popover-foreground focus-visible:not-sr-only focus-visible:absolute focus-visible:bottom-12 focus-visible:left-2 focus-visible:px-2 focus-visible:py-1 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
          onClick={() => {
            const seen = primitive.inView().flatMap((g) => g.marks.map((m) => m.move))
            // Newest first, as in a mark's own card.
            seen.sort((a, b) => Date.parse(b.ended_at) - Date.parse(a.ended_at))
            const beside = { left: 0, right: 0 }
            const at = new Date().toISOString()
            setOpen({ moves: seen, one: null, beside, keyboard: true, at })
          }}
        >
          Sudden moves in view
        </button>
      )}
      {open && (
        <MovesCard
          moves={moves}
          one={moves.find((m) => m.id === open.one) ?? null}
          onOpen={(move) => setOpen({ ...open, one: move?.id ?? null, keyboard: true })}
          asOf={data?.as_of ?? open.at}
          note={open.note}
          style={phone ? null : style(open.beside)}
          focus={open.keyboard}
          onClose={close}
        />
      )}
    </div>
  )
}

/**
 * Where sudden moves ended, on a Bitcoin market below 1w. Only the single live chart renders
 * this, as with the news marks; a replay draws none. Context, not a signal.
 */
export function MovesLayer({ instrument }: { instrument: string }) {
  const { timeframe } = useChart()
  return timeframe === '1w' || !isBitcoin(instrument) ? null : (
    <MovesOverlay key={timeframe} instrument={instrument} />
  )
}
