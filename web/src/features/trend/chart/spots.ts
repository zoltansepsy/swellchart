/** The name of the trend filter's strip, as a label for the layout. Pure. */
import { STRIP_GAP } from '@/features/chart/overlays/bottomBand'
import type { SpotLabel } from '@/features/chart/overlays/labels/types'
import { label } from '@/features/help/terms'

export const TREND_ID = 'trend-strip'

/** In the strip's row at the left, past the library's logo; further right where a candle is. */
export function stripName(size: () => { width: number; height: number }): SpotLabel {
  return {
    id: TREND_ID,
    text: label('trend-filter'),
    tone: 'muted',
    rank: 15.8,
    places: (w, h) => {
      const { width, height } = size()
      const y = height - STRIP_GAP - h
      return [56, 4, width / 3, width / 2, width - w - 4].map((x) => ({ x, y }))
    },
  }
}
