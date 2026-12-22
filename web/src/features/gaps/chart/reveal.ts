import type { IChartApi, ISeriesApi, UTCTimestamp } from 'lightweight-charts'

import type { Band } from '@/features/gaps/chart/model'

/**
 * shown: in view (autoscale is back on); scrolled: moved to it; older: older than the loaded bars,
 * the view went to the oldest bar so the chart loads a page; unreachable: older than the loaded
 * bars and no page can be loaded, the view was left alone.
 */
export type RevealResult = 'shown' | 'scrolled' | 'older' | 'unreachable'

/**
 * Brings a band into view: re-applies autoscale (so a selected band's range is in), then scrolls
 * (keeping the zoom) so its formation sits a quarter from the left, unless it is already on screen. A band older
 * than the loaded bars scrolls to the oldest bar, which makes the chart load older pages, but
 * only when `canPage`; otherwise the view stays where it is.
 */
export function revealBand(
  chart: IChartApi,
  series: ISeriesApi<'Candlestick'>,
  band: Pick<Band, 'from'>,
  canPage = true,
): RevealResult {
  series.priceScale().setAutoScale(true)
  const time = chart.timeScale()
  const range = time.getVisibleLogicalRange()
  if (!range) return 'shown'
  const width = range.to - range.from
  const first = series.dataByIndex(0)?.time as UTCTimestamp | undefined
  // Scrolling moves the right offset and keeps the bar spacing, so the zoom is the user's.
  const last = series.data().length - 1
  const scrollTo = (index: number, fromLeft: number) =>
    time.scrollToPosition(index + (1 - fromLeft) * width - last, false)
  if (first !== undefined && band.from < first) {
    if (!canPage) return 'unreachable'
    scrollTo(0, 0)
    return 'older'
  }
  const index = time.timeToIndex(band.from, true)
  if (index === null) return 'shown'
  if (index >= range.from + 1 && index <= range.to - 1) return 'shown'
  scrollTo(index, 0.25)
  return 'scrolled'
}
