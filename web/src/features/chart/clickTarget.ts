/**
 * Clicks on what the overlays draw (docs/decisions.md, "Taps on the chart").
 *
 * A mouse goes by the hover information alone, so each overlay reacts to what the library says is
 * under the pointer. A finger moves no crosshair: that information is then empty, or what a long
 * press left behind. So a tap ignores it and asks every overlay's own primitive, with a finger's
 * reach, and only one of them reacts.
 */
import type { IChartApi, MouseEventParams, PrimitiveHoveredItem } from 'lightweight-charts'
import { useEffect, useRef } from 'react'

import { useChart } from '@/features/chart/overlays/hooks'

/** How far from a shape a finger still reaches it, in px. */
export const TOUCH_HIT = 16

/** Which overlay wins where two are equally near: the first of these. */
export const CLICK_ORDER = {
  positions: 0,
  plans: 1,
  scenarios: 2,
  gaps: 3,
  fvgs: 4,
  roadmap: 5,
  news: 6,
  moves: 7,
  /** Marks with no click target of their own: a card and nothing else. */
  marks: 8,
} as const

export type TouchHit = PrimitiveHoveredItem & { externalId: string; distance: number }

/**
 * A label or pill right under the finger first, then lines, then labels nearby, then bands. Labels
 * and pills are on the top layer; a line has priority 1, a band 0.
 */
function tier(hit: TouchHit): number {
  if (hit.zOrder === 'top' && hit.distance === 0) return -1
  if (hit.zOrder === 'top') return 1
  return hit.hitTestPriority === 1 ? 0 : 2
}

/** The hit a finger means: the best tier, then the nearest; the first of equals. */
export function nearest(hits: Iterable<TouchHit | null>): TouchHit | null {
  let best: TouchHit | null = null
  for (const hit of hits) {
    if (!hit) continue
    const better = best === null ? -1 : tier(hit) - tier(best) || hit.distance - best.distance
    if (better < 0) best = hit
  }
  return best
}

/** From a point to a rectangle (a horizontal line is a flat one); 0 inside. */
export function rectDistance(
  x: number,
  y: number,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
): number {
  return Math.hypot(
    Math.max(Math.min(x1, x2) - x, 0, x - Math.max(x1, x2)),
    Math.max(Math.min(y1, y2) - y, 0, y - Math.max(y1, y2)),
  )
}

export interface ClickPoint {
  x: number
  y: number
}

interface ClickTarget {
  order: number
  /** The overlay's own hit test, with a finger's reach, in the price pane's coordinates. */
  touchHit: (x: number, y: number, reach: number) => TouchHit | null
  /** `id` is what was clicked, possibly another overlay's; null: nothing is left for this one. */
  onClick: (id: string | null, point: ClickPoint | undefined) => void
}

/**
 * Told of every click or tap: the mark it was on and where. A click has reached its target by then.
 * A tap (`touch`) is told before: a watch that answers true keeps it, and no target reacts to it.
 */
type ClickWatch = (
  id: string | null,
  point: ClickPoint | undefined,
  touch: boolean,
) => boolean | void

interface ChartClicks {
  targets: Set<ClickTarget>
  watches: Set<ClickWatch>
  dispose: () => void
}

const charts = new WeakMap<IChartApi, ChartClicks>()

function listen(chart: IChartApi, hovered: () => string | undefined): ChartClicks {
  const targets = new Set<ClickTarget>()
  const watches = new Set<ClickWatch>()
  const element = chart.chartElement()
  // The library's click says no pointer type: the press that led to it does.
  let touch = false
  // A click that is no tap on a shape: the library calls a pinch whose first finger stayed put a
  // tap, and the tap that removes a crosshair clicks too.
  let ignored = false
  const onDown = (e: PointerEvent) => {
    ignored = e.isPrimary === false
    touch = e.pointerType === 'touch' || e.pointerType === 'pen'
  }
  // The library reports the removal before the click. A press that leaves the crosshair up (in
  // another pane, on another chart) reports none.
  const onCrosshair = (param: MouseEventParams) => {
    if (param.point === undefined) ignored = true
  }
  const onClick = (param: MouseEventParams) => {
    if (touch && ignored) return
    const point = param.point
    // Before any of them reacts: a reaction may add or remove targets.
    const all = [...targets].sort((a, b) => a.order - b.order)
    if (!touch) {
      const id: unknown = param.hoveredInfo?.objectId ?? param.hoveredObjectId ?? hovered()
      const named = typeof id === 'string' ? id : null
      for (const t of all) t.onClick(named, point)
      for (const watch of [...watches]) watch(named, point, false)
      return
    }
    // Only the first pane has overlays.
    const hits =
      point && (param.paneIndex ?? 0) === 0
        ? all.map((t) => t.touchHit(point.x, point.y, TOUCH_HIT))
        : []
    const hit = nearest(hits)
    const winner = hit ? all[hits.indexOf(hit)] : undefined
    let kept = false
    for (const watch of [...watches])
      kept = watch(hit?.externalId ?? null, point, true) === true || kept
    for (const t of all) t.onClick(!kept && t === winner ? hit!.externalId : null, point)
  }
  element.addEventListener('pointerdown', onDown, true)
  chart.subscribeClick(onClick)
  chart.subscribeCrosshairMove(onCrosshair)
  return {
    targets,
    watches,
    dispose: () => {
      chart.unsubscribeClick(onClick)
      chart.unsubscribeCrosshairMove(onCrosshair)
      element.removeEventListener('pointerdown', onDown, true)
    },
  }
}

function clicksOf(chart: IChartApi, hovered: () => string | undefined): ChartClicks {
  let clicks = charts.get(chart)
  if (!clicks) charts.set(chart, (clicks = listen(chart, hovered)))
  return clicks
}

function release(chart: IChartApi, clicks: ChartClicks) {
  if (clicks.targets.size > 0 || clicks.watches.size > 0) return
  clicks.dispose()
  charts.delete(chart)
}

/** Takes part in the chart's clicks and taps while mounted. */
export function useClickTarget({ order, touchHit, onClick }: ClickTarget) {
  const { chart, store } = useChart()
  const latest = useRef({ touchHit, onClick })
  useEffect(() => {
    latest.current = { touchHit, onClick }
  })
  useEffect(() => {
    const clicks = clicksOf(chart, () => store.getState().hovered?.id)
    const target: ClickTarget = {
      order,
      touchHit: (x, y, reach) => latest.current.touchHit(x, y, reach),
      onClick: (id, point) => latest.current.onClick(id, point),
    }
    clicks.targets.add(target)
    return () => {
      clicks.targets.delete(target)
      release(chart, clicks)
    }
  }, [chart, store, order])
}

/** Hears of every click and tap on the chart (see `ClickWatch`). */
export function useClickWatch(watch: ClickWatch) {
  const { chart, store } = useChart()
  const latest = useRef(watch)
  useEffect(() => {
    latest.current = watch
  })
  useEffect(() => {
    const clicks = clicksOf(chart, () => store.getState().hovered?.id)
    const own: ClickWatch = (id, point, touch) => latest.current(id, point, touch)
    clicks.watches.add(own)
    return () => {
      clicks.watches.delete(own)
      release(chart, clicks)
    }
  }, [chart, store])
}
