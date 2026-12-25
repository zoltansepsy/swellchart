import type {
  IPrimitivePaneRenderer,
  ISeriesPrimitive,
  Logical,
  PrimitiveHoveredItem,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import { TF_SECONDS } from '@/features/chart/candles'
import { rectDistance } from '@/features/chart/clickTarget'
import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import type { ChartController } from '@/features/chart/controller'
import { ABOVE_RELEASES, NEWS_SIZE } from '@/features/chart/overlays/bottomBand'
import { ViewKey } from '@/features/gaps/chart/viewKey'
import { barsPerCell, groupMarks, type MarkGroup } from '@/features/news/chart/newsMarks'
import type { MarksTimeframe, NewsMark } from '@/lib/news'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

const FONT_SIZE = 10
/** The chart's font is monospaced: a count's width follows from its length. */
const CHAR = FONT_SIZE * 0.6
export const SINCE_TEXT = 'News marks start here'
export const BEFORE_TEXT = 'No news marks this far back'

interface Glyph extends MarkGroup {
  x: number
  width: number
  label: string
}

/**
 * News marks as neutral squares with their count, in the row above the release names. Left of the
 * time the marks are complete from, it says so: an empty stretch there does not mean no news.
 */
export class NewsPrimitive implements ISeriesPrimitive {
  private marks: readonly NewsMark[] = []
  private since: number | null = null
  private glyphs: Glyph[] = []
  /** The x from which the marks are complete; null: unknown. */
  private sinceX: number | null = null
  private paneWidth = 0
  private paneHeight = 0
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private colors: ChartColors | null = null
  private readonly viewKey = new ViewKey()
  /** The bar index of each time, which scrolling does not change: the bars that change it. */
  private readonly bars = new Map<number, number>()
  private barsOf = ''

  private readonly controller: Pick<ChartController, 'timeToLogical' | 'logicalToX'>
  private readonly step: number

  constructor(
    controller: Pick<ChartController, 'timeToLogical' | 'logicalToX'>,
    timeframe: MarksTimeframe,
  ) {
    this.controller = controller
    this.step = TF_SECONDS[timeframe]
  }

  /** `marks` newest first; `since` in seconds. */
  setMarks(marks: readonly NewsMark[], since: number | null): void {
    this.marks = marks
    this.since = since
    this.bars.clear()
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
    this.bars.clear()
    this.glyphs = []
  }

  /** The glyphs in view, left to right. */
  inView(): (MarkGroup & { x: number })[] {
    this.updateAllViews()
    return this.glyphs.filter((g) => g.x >= 0 && g.x <= this.paneWidth).reverse()
  }

  /** The marks of the glyph that `hitTest` named. */
  marksAt(externalId: string): NewsMark[] | null {
    return this.glyphs.find((g) => idOf(g) === externalId)?.marks ?? null
  }

  /**
   * The index of the bar that holds a time. A time when the market was closed belongs to the next
   * bar: the one before it ended before the news.
   */
  private barAt(seconds: number): number | null {
    let index = this.bars.get(seconds)
    if (index === undefined) {
      const logical = this.controller.timeToLogical(seconds)
      if (logical === null) return null
      index = Math.floor(logical + 1e-6)
      const bar = this.param?.series.dataByIndex(index)
      if (bar && seconds >= Number(bar.time) + this.step) index += 1
      this.bars.set(seconds, index)
    }
    return index
  }

  private barX(index: number): number | null {
    return this.controller.logicalToX(index as Logical)
  }

  updateAllViews(): void {
    const param = this.param
    if (!param) return
    const time = param.chart.timeScale()
    const range = time.getVisibleLogicalRange()
    const first = param.series.dataByIndex(0)
    // MismatchDirection.NearestLeft (-1): the newest bar.
    const last = param.series.dataByIndex(Number.MAX_SAFE_INTEGER, -1)
    this.paneHeight = param.chart.paneSize(0).height
    this.paneWidth = time.width()
    const key = this.viewKey.next
    key.length = 0
    key.push(
      range ? range.from : NaN,
      range ? range.to : NaN,
      this.paneWidth,
      first ? Number(first.time) : NaN,
      last ? Number(last.time) : NaN,
    )
    if (this.viewKey.same()) return
    this.glyphs = []
    this.sinceX = null
    if (!range || !last) return
    const barsOf = `${key[3]} ${key[4]}`
    if (barsOf !== this.barsOf) {
      this.bars.clear()
      this.barsOf = barsOf
    }
    // Only now: the options are a copy, and this runs many times a frame.
    const { barSpacing } = time.options()
    const cell = barsPerCell(barSpacing) * this.step
    for (const group of groupMarks(this.marks, cell, barSpacing, (t) => this.barAt(t))) {
      const x = this.barX(group.bar)
      if (x === null) continue
      const label = String(group.marks.length)
      this.glyphs.push({ ...group, x, label, width: Math.max(NEWS_SIZE, label.length * CHAR + 6) })
    }
    const since = this.since === null ? null : this.barAt(this.since)
    if (since !== null) this.sinceX = this.barX(since)
  }

  private top(): number {
    return this.paneHeight - ABOVE_RELEASES - NEWS_SIZE
  }

  hitTest(x: number, y: number, reach = 0): (PrimitiveHoveredItem & { distance: number }) | null {
    const top = this.top()
    let best: { glyph: Glyph; distance: number } | null = null
    for (const glyph of this.glyphs) {
      const half = glyph.width / 2
      const distance = rectDistance(x, y, glyph.x - half, top, glyph.x + half, top + NEWS_SIZE)
      if (distance <= reach && (!best || distance < best.distance)) best = { glyph, distance }
    }
    if (!best) return null
    return {
      externalId: idOf(best.glyph),
      zOrder: 'top',
      cursorStyle: 'pointer',
      hitTestPriority: 1,
      distance: best.distance,
    }
  }

  private readonly renderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => this.drawGlyphs(target),
  }
  private readonly views = [{ zOrder: () => 'top' as const, renderer: () => this.renderer }]

  private drawGlyphs(target: DrawTarget) {
    const colors = this.colors
    if (!colors) return
    target.useMediaCoordinateSpace(({ context }) => {
      const top = this.top()
      const middle = top + NEWS_SIZE / 2
      context.font = `${FONT_SIZE}px ${CHART_FONT}`
      context.textBaseline = 'middle'
      this.drawSince(context, colors, top, middle)
      context.textAlign = 'center'
      context.lineWidth = 1
      const edge = colors.tone('muted')
      for (const { x, width, label } of this.glyphs) {
        if (x + width / 2 < 0 || x - width / 2 > this.paneWidth) continue
        const left = Math.round(x - width / 2)
        context.fillStyle = colors.background
        context.fillRect(left, top, Math.round(width), NEWS_SIZE)
        context.strokeStyle = edge
        context.strokeRect(left + 0.5, top + 0.5, Math.round(width) - 1, NEWS_SIZE - 1)
        context.fillStyle = colors.text
        context.fillText(label, x, middle)
      }
      context.textAlign = 'start'
    })
  }

  private drawSince(
    context: CanvasRenderingContext2D,
    colors: ChartColors,
    top: number,
    middle: number,
  ) {
    if (this.sinceX === null) return
    context.textAlign = 'right'
    context.fillStyle = colors.tone('muted')
    if (this.sinceX > this.paneWidth) {
      context.fillText(BEFORE_TEXT, this.paneWidth - 4, middle)
      return
    }
    // Left of the room the first glyph takes.
    const edge = Math.round(this.sinceX - MARK_ROOM)
    if (edge <= 0) return
    context.fillRect(edge, top, 1, NEWS_SIZE)
    const width = SINCE_TEXT.length * CHAR
    if (edge - 4 - width >= 0) {
      context.fillText(SINCE_TEXT, edge - 4, middle)
      return
    }
    // No room on the left: to the right, unless a mark is there. The line then stands alone.
    const end = edge + 4 + width
    if (this.glyphs.some((g) => g.x + g.width / 2 > edge && g.x - g.width / 2 < end + 4)) return
    context.textAlign = 'left'
    context.fillText(SINCE_TEXT, edge + 4, middle)
  }

  paneViews() {
    return this.views
  }
}

/** Half the widest glyph, and a little. */
const MARK_ROOM = 14

const idOf = (group: MarkGroup) => `news:${group.marks[0]!.id}`
