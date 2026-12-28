import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react'
import { useStore } from 'zustand'

import { useLayout } from '@/app/layout'
import { CLICK_ORDER, useClickTarget, useClickWatch } from '@/features/chart/clickTarget'
import { findMark, type MarkSource } from '@/features/chart/overlays/marks'
import { useChart, useCloseOnPan, useRegistry } from '@/features/chart/overlays/hooks'
import { useChartList } from '@/stores/chartList'

// The card and the list load with the first mark that is asked about.
const ChartHint = lazy(() => import('@/features/chart/overlays/ChartHint'))
const ChartList = lazy(() => import('@/features/chart/overlays/ChartList'))

/** How long a pointer rests on a mark before its card opens. */
export const HOVER_DELAY = 120

export interface MarkAt {
  id: string
  x: number
  y: number
  /** Chosen in the list: the keyboard moves into the card, and Esc takes it back. */
  listed?: boolean
}

/** The mark the pointer has rested on, unless a button is down (a drag passing over). */
function useRestedMark(): MarkAt | null {
  const { chart, store } = useChart()
  const hovered = useStore(store, (s) => s.hovered)
  const [rested, setRested] = useState<string | null>(null)
  const [down, setDown] = useState(false)
  const id = hovered?.id
  useEffect(() => {
    if (id === undefined) return
    const timer = window.setTimeout(() => setRested(id), HOVER_DELAY)
    return () => {
      window.clearTimeout(timer)
      setRested(null)
    }
  }, [id])
  useEffect(() => {
    const element = chart.chartElement()
    const press = () => setDown(true)
    const lift = () => setDown(false)
    element.addEventListener('pointerdown', press, true)
    window.addEventListener('pointerup', lift, true)
    window.addEventListener('pointercancel', lift, true)
    return () => {
      element.removeEventListener('pointerdown', press, true)
      window.removeEventListener('pointerup', lift, true)
      window.removeEventListener('pointercancel', lift, true)
    }
  }, [chart])
  return hovered && !down && rested === hovered.id ? hovered : null
}

/**
 * The card of the mark under the pointer or tapped, the button for the labels that have no room,
 * and the list "What is on the chart now". One per chart, after the layers.
 */
export function ChartMarks() {
  const { controller, marks } = useChart()
  const sources = useRegistry<string, MarkSource>(marks)
  const hovered = useRestedMark()
  const [pinned, setPinned] = useState<MarkAt | null>(null)
  const [listed, setListed] = useState(false)
  // The list's entry to come back to, after Esc on the card chosen there.
  const [back, setBack] = useState<string>()
  const opener = useRef<HTMLButtonElement>(null)
  const close = useCallback(() => setPinned(null), [])
  useCloseOnPan(close)

  const cardFor = (id: string) => {
    const found = findMark(sources, id)
    return found && !found.source.ownCard ? found : null
  }
  // A mark with no click target of its own is reached by a finger too.
  useClickTarget({
    order: CLICK_ORDER.marks,
    touchHit: (x, y, reach) =>
      controller.labels.hitTest(x, y, undefined, reach) ??
      [...sources.values()].map((s) => s.hit?.(x, y, reach) ?? null).find(Boolean) ??
      null,
    onClick: () => {},
  })
  // On a phone a tap shows the card first, for every mark; its "Details" then opens the rest. With
  // a mouse a mark that opens details does so at once.
  const phone = useLayout().mode === 'phone'
  useClickWatch((id, point, touch) => {
    const found = id ? cardFor(id) : null
    const first = touch && phone
    const pin = id && point && found && (first || !found.source.opens?.(id))
    setPinned(pin ? { id, ...point } : null)
    return Boolean(pin && first)
  })

  const dropped = useSyncExternalStore(controller.labels.subscribe, () => controller.labels.dropped)
  // The button's place too: it moves when a lower pane opens.
  useSyncExternalStore(controller.labels.subscribe, () => controller.labels.moreBox?.y)
  const more = controller.labels.moreBox
  const asked = useChartList((s) => s.asked)
  const [seen, setSeen] = useState(asked)
  if (asked !== seen) {
    setSeen(asked)
    setBack(undefined)
    if (!controller.labels.isQuiet) setListed(true)
  }

  // What the pointer is over wins over what was tapped.
  const shown = !pinned?.listed && hovered && cardFor(hovered.id) ? hovered : pinned
  return (
    <>
      {/* For the keyboard and screen readers, which cannot point at a mark. */}
      <button
        ref={opener}
        type="button"
        className="sr-only top-0 left-0 z-20 rounded-md border bg-popover text-xs text-popover-foreground focus-visible:not-sr-only focus-visible:absolute focus-visible:top-auto focus-visible:bottom-12 focus-visible:left-2 focus-visible:px-2 focus-visible:py-1 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
        onClick={() => {
          setBack(undefined)
          setListed(true)
        }}
      >
        What is on the chart now
      </button>
      {dropped > 0 && more && (
        <button
          type="button"
          // The box is 18 px high: the press area reaches further, above all under a finger.
          className="absolute z-10 rounded-md border bg-popover px-1.5 font-mono text-xs leading-none text-popover-foreground outline-none before:absolute before:-inset-1.5 focus-visible:ring-3 focus-visible:ring-ring/50 pointer-coarse:before:-inset-[11px]"
          style={{ left: more.x, top: more.y, height: more.h }}
          onClick={() => {
            setBack(undefined)
            setListed(true)
          }}
        >
          +{dropped} more {dropped === 1 ? 'label' : 'labels'}
        </button>
      )}
      <Suspense fallback={null}>
        {shown && (
          <ChartHint
            key={shown.listed ? `listed ${shown.id}` : 'pointed'}
            at={shown}
            pinned={shown === pinned}
            sources={sources}
            onClose={() => {
              close()
              if (shown.listed) opener.current?.focus()
            }}
            onEscape={() => {
              close()
              if (!shown.listed) return
              setBack(shown.id)
              setListed(true)
            }}
          />
        )}
        {listed && (
          <ChartList
            sources={sources}
            focus={back}
            onClose={() => setListed(false)}
            onChoose={(at) => {
              setListed(false)
              setPinned(at && { ...at, listed: true })
            }}
          />
        )}
      </Suspense>
    </>
  )
}
