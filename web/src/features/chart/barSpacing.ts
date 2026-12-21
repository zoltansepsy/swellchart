import type { IChartApi } from 'lightweight-charts'

/** Bar spacing as drawn: the options value does not follow wheel and pinch zoom. */
export function currentBarSpacing(chart: IChartApi): number {
  const range = chart.timeScale().getVisibleLogicalRange()
  const width = chart.timeScale().width()
  if (!range || width <= 0) return chart.timeScale().options().barSpacing
  return width / Math.max(1, range.to - range.from)
}
