import type { IChartApi } from 'lightweight-charts'

/** The chart's keys that move or zoom the view. */
const MOVE_KEYS = /^(ArrowLeft|ArrowRight|Home|End|\+|=|-)$/

/**
 * Calls `moved` when the user moves or zooms the chart: a press, the wheel or one of its keys.
 * A press on a control that lies over the chart moves nothing. For a view the app is still
 * bringing about: it must not pull the chart back. Returns the unsubscribe.
 */
export function onUserMove(chart: IChartApi, moved: () => void): () => void {
  const element = chart.chartElement()
  const host = element.closest('[data-chart-ready]') ?? element.parentElement
  const listener = (event: Event) => {
    if (event instanceof KeyboardEvent && !MOVE_KEYS.test(event.key)) return
    if (event.target instanceof Element && event.target.closest('button, [role="radio"]')) return
    moved()
  }
  const moves = ['pointerdown', 'wheel', 'keydown']
  for (const type of moves) {
    host?.addEventListener(type, listener, { capture: true, passive: true })
  }
  return () => {
    for (const type of moves) host?.removeEventListener(type, listener, { capture: true })
  }
}
