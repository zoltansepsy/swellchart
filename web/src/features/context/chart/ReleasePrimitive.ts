import type {
  IPrimitivePaneRenderer,
  ISeriesPrimitive,
  Logical,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import type { ChartColors } from '@/features/chart/colors'
import {
  placeMarks,
  type PlacedMark,
  type ReleaseMark,
} from '@/features/context/chart/releaseMarks'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

/**
 * Release times as thin vertical lines on the price pane. Their names are labels (`marks.ts`).
 * The lines take no hits and do not stretch the price scale.
 */
export class ReleasePrimitive implements ISeriesPrimitive {
  private marks: readonly ReleaseMark[] = []
  private placed: PlacedMark[] = []
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private colors: ChartColors | null = null

  private readonly timeToLogical: (time: number) => Logical | null
  private readonly logicalToX: (logical: number) => number | null

  constructor({
    timeToLogical,
    logicalToX,
  }: {
    timeToLogical: (time: number) => Logical | null
    logicalToX: (logical: number) => number | null
  }) {
    this.timeToLogical = timeToLogical
    this.logicalToX = logicalToX
  }

  private readonly lines: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => this.drawLines(target),
  }
  private readonly views = [{ zOrder: () => 'bottom' as const, renderer: () => this.lines }]

  setMarks(marks: readonly ReleaseMark[]) {
    this.marks = marks
    this.param?.requestUpdate()
  }

  applyColors(colors: ChartColors) {
    this.colors = colors
    this.param?.requestUpdate()
  }

  attached(param: SeriesAttachedParameter<Time, SeriesType>) {
    this.param = param
  }

  detached() {
    this.param = null
  }

  updateAllViews() {
    const param = this.param
    if (!param) return
    this.placed =
      placeMarks(
        this.marks,
        (time) => {
          const logical = this.timeToLogical(time)
          return logical === null ? null : this.logicalToX(logical)
        },
        param.chart.timeScale().width(),
      ) ?? []
  }

  private tone(state: PlacedMark['state'], colors: ChartColors): string {
    if (state === 'due') return colors.tone('warning')
    return colors.tone('muted', state === 'past' ? 0.35 : 0.8)
  }

  private drawLines(target: DrawTarget) {
    const { colors } = this
    if (!colors) return
    target.useBitmapCoordinateSpace(
      ({ context, bitmapSize, horizontalPixelRatio: h, verticalPixelRatio: v }) => {
        context.lineWidth = Math.max(1, Math.round(h))
        for (const mark of this.placed) {
          context.strokeStyle = this.tone(mark.state, colors)
          context.setLineDash(mark.state === 'coming' ? [4 * v, 4 * v] : [])
          const x = Math.round(mark.x * h) + (context.lineWidth % 2) / 2
          context.beginPath()
          context.moveTo(x, 0)
          context.lineTo(x, bitmapSize.height)
          context.stroke()
        }
        context.setLineDash([])
      },
    )
  }

  paneViews() {
    return this.views
  }
}
