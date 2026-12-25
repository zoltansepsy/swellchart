import type {
  IPrimitivePaneRenderer,
  ISeriesPrimitive,
  Logical,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import { ABOVE_STRIP, RELEASE_LABEL_HEIGHT } from '@/features/chart/overlays/bottomBand'
import {
  placeMarks,
  type PlacedMark,
  type ReleaseMark,
} from '@/features/context/chart/releaseMarks'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

const FONT_SIZE = 10
/** The chart's font is monospaced: a label's width follows from its length. */
const CHAR = FONT_SIZE * 0.6

/**
 * Release times as thin vertical lines on the price pane, their names near its bottom edge (the
 * legend is at the top), above the band the trend strip lies in. They take no hits and do not stretch the price scale.
 */
export class ReleasePrimitive implements ISeriesPrimitive {
  private marks: readonly ReleaseMark[] = []
  private placed: PlacedMark[] = []
  private height = 0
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
  private readonly labels: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => this.drawLabels(target),
  }
  private readonly views = [
    { zOrder: () => 'bottom' as const, renderer: () => this.lines },
    { zOrder: () => 'top' as const, renderer: () => this.labels },
  ]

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
    this.height = param.chart.paneSize(0).height
    this.placed = placeMarks(
      this.marks,
      (time) => {
        const logical = this.timeToLogical(time)
        return logical === null ? null : this.logicalToX(logical)
      },
      param.chart.timeScale().width(),
      (text) => text.length * CHAR,
    )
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

  private drawLabels(target: DrawTarget) {
    const { colors } = this
    if (!colors) return
    target.useMediaCoordinateSpace(({ context }) => {
      context.font = `${FONT_SIZE}px ${CHART_FONT}`
      context.textBaseline = 'middle'
      context.textAlign = 'center'
      const top = this.height - ABOVE_STRIP - RELEASE_LABEL_HEIGHT
      for (const mark of this.placed) {
        if (mark.label === null) continue
        const width = context.measureText(mark.label).width + 4
        context.fillStyle = colors.background
        context.fillRect(mark.x - width / 2, top, width, RELEASE_LABEL_HEIGHT)
        context.fillStyle = colors.tone(mark.state === 'due' ? 'warning' : 'muted')
        context.fillText(mark.label, mark.x, top + RELEASE_LABEL_HEIGHT / 2)
      }
      context.textAlign = 'start'
    })
  }

  paneViews() {
    return this.views
  }
}
