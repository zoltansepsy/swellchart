import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'

import { useLayout } from '@/app/layout'
import { CLICK_ORDER, useClickTarget } from '@/features/chart/clickTarget'
import { ABOVE_RELEASES, NEWS_ROW } from '@/features/chart/overlays/bottomBand'
import {
  useChart,
  useCloseOnPan,
  useSeriesPrimitive,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import { SPOT_HEIGHT } from '@/features/chart/overlays/labels/layout'
import { useMarks, type MarkSource } from '@/features/chart/overlays/marks'
import { useNewsMarks } from '@/features/news/api'
import { NewsCard } from '@/features/news/chart/NewsCard'
import { newsSummary } from '@/features/news/chart/newsMarks'
import { groupId, NewsPrimitive } from '@/features/news/chart/NewsPrimitive'
import { newsName, newsSpots } from '@/features/news/chart/spots'
import type { MarksTimeframe } from '@/lib/news'
import type { Logical } from 'lightweight-charts'

const CARD_WIDTH = 288
/** Keys that move the chart, and so the mark from under its card. */
const MOVES = new Set(['ArrowLeft', 'ArrowRight', 'Home', 'End', '+', '-', '=', '_'])

interface Open {
  /** The marks it shows. */
  ids: number[]
  style: CSSProperties
  /** Opened with the keyboard: the card takes the focus and gives it back. */
  keyboard: boolean
}

function NewsOverlay({ timeframe }: { timeframe: MarksTimeframe }) {
  const { chart, controller } = useChart()
  const { data } = useNewsMarks(timeframe)
  const phone = useLayout().mode === 'phone'
  const primitive = useSeriesPrimitive(
    useMemo(() => new NewsPrimitive(controller, timeframe), [controller, timeframe]),
  )
  useEffect(() => {
    const x = (bar: number) => controller.logicalToX(bar as Logical)
    const stop = primitive.listen((groups) => {
      controller.labels.setSpots(
        'news',
        newsSpots(groups, { x, size: () => chart.paneSize(0), phone }),
      )
      controller.setBottomRow('news', () => {
        const width = chart.timeScale().width()
        const seen = groups.some((group) => {
          const at = x(group.bar)
          return at !== null && at >= 0 && at <= width
        })
        return seen ? NEWS_ROW : 0
      })
    })
    primitive.setMarks(data?.marks ?? [])
    return () => {
      stop()
      controller.labels.setSpots('news', [])
      controller.setBottomRow('news', null)
    }
  }, [primitive, data, controller, chart, phone])
  useSummaryLine('news', data ? newsSummary(data) : null)

  const [open, setOpen] = useState<Open | null>(null)
  const button = useRef<HTMLButtonElement>(null)
  const holder = useRef<HTMLDivElement>(null)
  const close = useCallback(() => {
    // The keyboard must not be left in a card that is gone.
    if (holder.current?.contains(document.activeElement)) button.current?.focus()
    setOpen(null)
  }, [])

  /** Above the row of marks, beside `x`, inside the chart. */
  const place = (x: number): CSSProperties => {
    const box = chart.chartElement()
    const width = Math.min(CARD_WIDTH, box.clientWidth - 16)
    const height = chart.paneSize(0).height
    const above = ABOVE_RELEASES + SPOT_HEIGHT + 4
    return {
      width,
      left: Math.max(8, Math.min(x - width / 2, box.clientWidth - width - 8)),
      bottom: box.clientHeight - height + above,
      maxHeight: height - above - 8,
    }
  }

  const source = useMemo<MarkSource>(
    () => ({
      group: 'Other',
      // Its own card, with the headlines, opens instead of the chart's.
      ownCard: true,
      card: (id) => {
        const marks = primitive.marksAt(id)
        return marks && { name: newsName(marks.length), term: 'news-mark', lines: [] }
      },
      list: () => primitive.inView().map((g) => ({ id: groupId(g), price: null })),
      select: (id) => {
        const marks = primitive.marksAt(id)
        if (marks) setOpen({ ids: marks.map((m) => m.id), style: place(0), keyboard: true })
      },
    }),
    // `place` only reads the chart.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [primitive],
  )
  useMarks('news', source)

  useClickTarget({
    order: CLICK_ORDER.news,
    touchHit: (x, y, reach) => controller.labels.hitTest(x, y, 'news', reach),
    onClick: (id, point) => {
      const marks = id && point ? primitive.marksAt(id) : null
      setOpen(
        marks && point
          ? { ids: marks.map((m) => m.id), style: place(point.x), keyboard: false }
          : null,
      )
    },
  })
  useCloseOnPan(close)

  const isOpen = open !== null
  useEffect(() => {
    if (!isOpen) return
    const frame = holder.current!.parentElement!
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as Node
      // Not the keys of a dialog that is open over the chart.
      if (target !== document.body && !frame.contains(target)) return
      if (e.key === 'Escape') {
        // The card only: not the selection behind it.
        e.stopPropagation()
        close()
      } else if (target === frame && MOVES.has(e.key)) close()
    }
    const onDown = (e: PointerEvent) => {
      const target = e.target as Node
      // Presses on the chart itself are the click target's.
      if (holder.current?.contains(target) || chart.chartElement().contains(target)) return
      close()
    }
    document.addEventListener('keydown', onKey, true)
    document.addEventListener('pointerdown', onDown, true)
    return () => {
      document.removeEventListener('keydown', onKey, true)
      document.removeEventListener('pointerdown', onDown, true)
    }
  }, [isOpen, close, chart])

  const shown = open && data ? data.marks.filter((m) => open.ids.includes(m.id)) : []
  return (
    <div ref={holder}>
      {data && data.marks.length > 0 && (
        // For the keyboard, which cannot point at a mark: seen while it has the focus.
        <button
          ref={button}
          type="button"
          className="sr-only top-0 left-0 z-20 rounded-md border bg-popover text-xs text-popover-foreground focus-visible:not-sr-only focus-visible:absolute focus-visible:top-auto focus-visible:bottom-12 focus-visible:left-2 focus-visible:px-2 focus-visible:py-1 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
          onClick={() => {
            const ids = primitive.inView().flatMap((g) => g.marks.map((m) => m.id))
            // Newest first, as the marks are.
            setOpen({ ids, style: place(0), keyboard: true })
          }}
        >
          News headlines in view
        </button>
      )}
      {open && data && (
        <NewsCard
          marks={shown}
          asOf={data.as_of}
          officialOnly={data.official_only}
          since={data.since}
          style={open.style}
          focus={open.keyboard}
          onClose={close}
        />
      )}
    </div>
  )
}

/**
 * The news marks, on every timeframe below 1w. Only the single live chart renders this, as with
 * plans. Context, not a signal.
 */
export function NewsLayer() {
  const { timeframe } = useChart()
  return timeframe === '1w' ? null : <NewsOverlay key={timeframe} timeframe={timeframe} />
}
