import type {
  IPrimitivePaneRenderer,
  ISeriesPrimitive,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import type { ChartColors } from '@/features/chart/colors'
import type { ChartController } from '@/features/chart/controller'
import { STRIP_GAP, STRIP_MAX_HEIGHT } from '@/features/chart/overlays/bottomBand'
import { ViewKey } from '@/features/gaps/chart/viewKey'
import type { StripLevel, StripSpan } from '@/features/trend/chart/strip'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

/** Height carries the level, so that it does not rest on colour alone. */
const LOOK = {
  flat: { height: 2, tone: 'muted', alpha: 0.6 },
  half: { height: 4, tone: 'accent', alpha: 0.55 },
  full: { height: STRIP_MAX_HEIGHT, tone: 'accent', alpha: 0.9 },
} as const

interface Block {
  left: number
  right: number
  level: StripLevel
}

/**
 * The trend filter's history as a thin strip along the bottom of the price pane, in the space the
 * price scale leaves free under the candles.
 */
export class TrendStripPrimitive implements ISeriesPrimitive<Time> {
  private spans: readonly StripSpan[] = []
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private colors: ChartColors | null = null
  private blocks: Block[] = []
  private readonly viewKey = new ViewKey()

  private readonly controller: Pick<ChartController, 'timeToLogical' | 'logicalToX'>

  constructor(controller: Pick<ChartController, 'timeToLogical' | 'logicalToX'>) {
    this.controller = controller
  }

  setSpans(spans: readonly StripSpan[]): void {
    this.spans = spans
    this.viewKey.reset()
    this.param?.requestUpdate()
  }

  applyColors(colors: ChartColors): void {
    this.colors = colors
    this.param?.requestUpdate()
  }

  attached(param: SeriesAttachedParameter<Time, SeriesType>): void {
    this.param = param
    this.viewKey.reset()
  }

  detached(): void {
    this.param = null
    this.viewKey.reset()
    this.blocks = []
  }

  updateAllViews(): void {
    const param = this.param
    if (!param) return
    const time = param.chart.timeScale()
    const range = time.getVisibleLogicalRange()
    const first = param.series.dataByIndex(0)
    // MismatchDirection.NearestLeft (-1): the newest bar.
    const last = param.series.dataByIndex(Number.MAX_SAFE_INTEGER, -1)
    const width = time.width()
    const key = this.viewKey.next
    key.length = 0
    key.push(
      range ? range.from : NaN,
      range ? range.to : NaN,
      width,
      first ? Number(first.time) : NaN,
      last ? Number(last.time) : NaN,
    )
    if (this.viewKey.same()) return
    this.blocks = []
    if (!range || !last) return
    const end = this.controller.timeToLogical(Number(last.time))
    if (end === null) return
    // The first bar that opens at or after a time; CME's daily bars need not open at 00:00 UTC.
    const barAt = (t: number) => Math.ceil(this.controller.timeToLogical(t)! - 1e-6)
    for (const span of this.spans) {
      const from = Math.max(0, barAt(span.from))
      // Nothing is drawn past the newest bar.
      const to = Math.min(barAt(span.to), Math.round(end) + 1)
      if (to <= from || to < range.from || from > range.to + 1) continue
      // A bar's left edge is half a bar before its middle.
      const left = this.controller.logicalToX(from - 0.5)
      const right = this.controller.logicalToX(to - 0.5)
      if (left === null || right === null || right <= 0 || left >= width) continue
      this.blocks.push({ left, right, level: span.level })
    }
  }

  private readonly renderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => {
      const colors = this.colors
      if (!colors || this.blocks.length === 0) return
      target.useMediaCoordinateSpace(({ context, mediaSize }) => {
        for (const { left, right, level } of this.blocks) {
          const { height, tone, alpha } = LOOK[level]
          context.fillStyle = colors.tone(tone, alpha)
          context.fillRect(left, mediaSize.height - STRIP_GAP - height, right - left, height)
        }
      })
    },
  }
  private readonly views = [{ zOrder: () => 'normal' as const, renderer: () => this.renderer }]

  paneViews() {
    return this.views
  }
}
