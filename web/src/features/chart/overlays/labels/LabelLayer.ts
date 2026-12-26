import type {
  IChartApi,
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesApi,
  ISeriesPrimitive,
  Logical,
} from 'lightweight-charts'

import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import { priceFormatter } from '@/lib/format'

import {
  COMPACT_WIDTH,
  EDGE,
  GAP,
  columnWidth,
  createColumn,
  layoutColumn,
  layoutSpots,
  leaderPath,
  lineEnd,
  prepareLevels,
  type Column,
  type LevelRow,
  type Measure,
  type PlacedSpot,
  type Segment,
} from './layout'
import type { Box, LevelKind, LevelLabel, LevelLine, SpotLabel } from './types'
import type { Tone } from '@/features/chart/overlays/types'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

const FONT = `500 12px ${CHART_FONT}`
/** The axis keeps at least this width while it has boxes, so that it does not jump. */
const AXIS_WIDTH = 78
const PHONE_AXIS_WIDTH = 62
/** Numbers of the axis whose middle is closer than this to a box's middle are left out. */
const BLANK = 19
/** A number of the axis this close to the pane's top or bottom would be cut. */
const AXIS_EDGE = 7
/** Above this, the axis and its boxes show whole numbers. */
const WHOLE_ABOVE = 10_000
/** The newest candle's column, which no spot label covers. */
const CANDLE_COLUMN = 24
/** How far a pointer may miss a box. */
const REACH = 2
const DASHES: Record<LevelLine, number[]> = { solid: [], dashed: [6, 4], dotted: [2, 3] }
const OUTLINE: Record<Exclude<LevelKind, 'own'>, { dash: number[]; alpha: number }> = {
  plan: { dash: [], alpha: 1 },
  roadmap: { dash: [], alpha: 1 },
  gap: { dash: [], alpha: 0.7 },
  count: { dash: [3, 2], alpha: 0.7 },
  price: { dash: [], alpha: 0.55 },
}

const whole = priceFormatter(0)

/** As PositionPrimitive's: User Timing around `fn` when the perf story asks for it. */
function measured(name: string, fn: () => void) {
  if (!(globalThis as { __labelPerf?: boolean }).__labelPerf) {
    fn()
    return
  }
  const start = performance.now()
  fn()
  performance.measure(name, { start, end: performance.now() })
}

export interface LabelHost {
  chart: IChartApi
  series: ISeriesApi<'Candlestick'>
  colors: () => ChartColors
  /** The instrument's price with all its decimals. */
  format: () => (price: number) => string
  current: () => number | null
  /** The newest bar's logical index. */
  newest: () => number | null
}

/**
 * Owns every label of the price pane: it places them together (`layout.ts`) and draws them, their
 * level lines and a box on the price axis for each level.
 *
 * Nothing about the chart changes until a layer asks for a label, and everything is put back when
 * the last label is gone. While there are level labels the axis has a fixed least width, its
 * numbers near a box are left out, the last-price box is off (give a "Price now" level) and there
 * is room for the column right of the newest candle.
 */
export class LabelLayer implements ISeriesPrimitive {
  private readonly host: LabelHost
  private readonly levelSets = new Map<string, readonly LevelLabel[]>()
  private readonly spotSets = new Map<string, readonly SpotLabel[]>()
  private readonly reservedSets = new Map<string, readonly Box[]>()
  private readonly listeners = new Set<() => void>()
  private readonly widths = new Map<string, number>()
  private context: CanvasRenderingContext2D | null = null

  private attachedNow = false
  private disposed = false
  private requestUpdate: (() => void) | null = null
  /** Rises with every change of labels, colours, font or format. */
  private version = 0
  private preparedVersion = -1
  private rows: LevelRow[] = []
  private column: Column = createColumn(0)
  /** Where each prepared row is in the column, or -1. */
  private slotOf = new Int32Array(0)
  private spots: SpotLabel[] = []
  private placedSpots: PlacedSpot[] = []
  private droppedCount = 0
  private columnSize = 0
  /** The pane width `columnSize` was measured for. */
  private columnFor = 0
  /** Each row's price as the axis shows it, and the widest of them. */
  private axisTexts: string[] = []
  private axisWidest = 0
  private tones = new Map<string, string>()
  private toneColors: ChartColors | null = null
  private paneWidth = 0
  private paneHeight = 0
  private reserved: Box[] = []
  private reservedKey = ''
  private readonly key = new Float64Array(10).fill(NaN)

  /** The boxes the axis numbers were last left out around, and where they are now. */
  private blanked = NaN
  private boxes = 0
  private syncing = false
  /** What the chart is changed to; null while it is as the controller made it. */
  private applied: { offset: number; width: number; rightOffset: number } | null = null
  private axisVersion = -1

  constructor(host: LabelHost) {
    this.host = host
  }

  private readonly measure: Measure = (text) => {
    let width = this.widths.get(text)
    if (width === undefined) {
      this.context ??= document.createElement('canvas').getContext('2d')
      if (this.context) this.context.font = FONT
      width = this.context?.measureText(text).width ?? 0
      this.widths.set(text, width)
    }
    return width
  }

  // ---- what the layers ask for ------------------------------------------------------------------

  setLevels(owner: string, levels: readonly LevelLabel[]) {
    this.put(this.levelSets, owner, levels)
  }

  setSpots(owner: string, spots: readonly SpotLabel[]) {
    this.put(this.spotSets, owner, spots)
  }

  /** Boxes of the price pane that no label may cover, such as a reading line over the chart. */
  setReserved(owner: string, boxes: readonly Box[]) {
    this.put(this.reservedSets, owner, boxes)
  }

  private put<T>(sets: Map<string, readonly T[]>, owner: string, items: readonly T[]) {
    if (this.disposed) return
    if (items.length === 0) {
      if (!sets.delete(owner)) return
    } else if (sets.get(owner) === items) return
    else sets.set(owner, items)
    this.changed()
  }

  /** Colours or the price format changed. */
  invalidate() {
    this.changed()
  }

  /** The chart's font has loaded: every width was measured with another. */
  remeasure() {
    this.widths.clear()
    this.changed()
  }

  private changed() {
    if (this.disposed) return
    this.version++
    const wanted = this.levelSets.size > 0 || this.spotSets.size > 0
    if (wanted && !this.attachedNow) {
      this.attachedNow = true
      this.host.series.attachPrimitive(this)
    }
    if (!wanted && this.attachedNow) {
      this.attachedNow = false
      this.host.series.detachPrimitive(this)
      this.rows = []
      this.column = createColumn(0)
      this.placedSpots = []
      this.boxes = 0
      this.columnSize = 0
      this.key.fill(NaN)
      this.report(0)
    }
    this.requestUpdate?.()
    if (this.attachedNow || this.applied) this.schedule()
  }

  /** How many labels have no room. */
  get dropped(): number {
    return this.droppedCount
  }

  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener)
    return () => void this.listeners.delete(listener)
  }

  private report(dropped: number) {
    if (dropped === this.droppedCount) return
    this.droppedCount = dropped
    queueMicrotask(() => {
      for (const listener of this.listeners) listener()
    })
  }

  /** The chart is going away: nothing may be touched any more. */
  dispose() {
    this.disposed = true
    this.listeners.clear()
  }

  // ---- layout -----------------------------------------------------------------------------------

  attached({ requestUpdate }: { requestUpdate: () => void }) {
    this.requestUpdate = requestUpdate
  }

  detached() {
    this.requestUpdate = null
  }

  updateAllViews() {
    measured('labels:updateAllViews', () => this.ensure())
  }

  /** Lays out again when something the layout reads has changed. */
  private ensure() {
    if (!this.attachedNow || this.disposed) return
    const { chart, series } = this.host
    const time = chart.timeScale()
    // The plot's own size: the time scale says another width while it is hidden.
    const { width, height } = chart.paneSize(0)
    if (width <= 0 || height <= 0) return
    const key = this.key
    let same = true
    const read = (i: number, value: number | null) => {
      const next = value ?? -1
      if (key[i] !== next) {
        key[i] = next
        same = false
      }
    }
    read(0, this.version)
    read(1, width)
    read(2, height)
    read(3, series.coordinateToPrice(0))
    read(4, series.coordinateToPrice(height / 2))
    read(5, series.coordinateToPrice(height))
    read(6, time.logicalToCoordinate(0 as Logical))
    read(7, time.logicalToCoordinate(100 as Logical))
    read(8, this.host.current())
    read(9, this.host.newest())
    if (same) return
    this.layout(width, height)
  }

  private layout(width: number, height: number) {
    const { series, chart } = this.host
    if (this.preparedVersion !== this.version) {
      this.preparedVersion = this.version
      this.rows = prepareLevels([...this.levelSets.values()].flat(), this.host.format())
      this.axisTexts = this.rows.map((row) => this.axisText(row.price))
      this.axisWidest = this.axisTexts.reduce((w, t) => Math.max(w, Math.ceil(this.measure(t))), 0)
      this.columnFor = 0
      this.column = createColumn(this.rows.length)
      this.slotOf = new Int32Array(this.rows.length)
      this.spots = [...this.spotSets.values()].flat()
      this.reservedKey = ''
    }
    this.findReserved(width, height)
    this.paneWidth = width
    this.paneHeight = height
    if (width !== this.columnFor) {
      this.columnFor = width
      this.columnSize = columnWidth(this.rows, width, this.measure)
    }

    const column = layoutColumn(
      this.rows,
      {
        width,
        height,
        current: this.host.current(),
        toY: (price) => series.priceToCoordinate(price),
        measure: this.measure,
        reserved: this.reserved,
        column: this.columnSize,
      },
      this.column,
    )
    this.slotOf.fill(-1)
    let boxes = column.length * 1e7
    for (let i = 0; i < column.length; i++) {
      const slot = column.slots[i]!
      this.slotOf[slot.row] = i
      boxes += Math.round(slot.y) * (i + 1)
    }
    this.boxes = boxes

    let dropped = column.dropped
    if (this.spots.length > 0) {
      const taken: Box[] = [...this.reserved]
      const leaders: Segment[] = []
      const newest = this.host.newest()
      const x =
        newest === null ? null : chart.timeScale().logicalToCoordinate(newest as unknown as Logical)
      if (x !== null) taken.push({ x: x - CANDLE_COLUMN / 2, y: 0, w: CANDLE_COLUMN, h: height })
      for (let i = 0; i < column.length; i++) {
        const slot = column.slots[i]!
        taken.push(slot)
        const path = leaderPath(slot, width)
        for (let p = 1; p < path.length; p++) leaders.push({ from: path[p - 1]!, to: path[p]! })
      }
      const spots = layoutSpots(this.spots, {
        width,
        height,
        measure: this.measure,
        taken,
        leaders,
      })
      this.placedSpots = spots.placed
      dropped += spots.dropped
    } else this.placedSpots = []
    this.report(dropped)
    if ((this.rows.length > 0 && this.boxes !== this.blanked) || this.needsAxis()) this.schedule()
  }

  /** The layers' boxes and the library's logo (its licence asks for it to show). */
  private findReserved(width: number, height: number) {
    const key = `${width}x${height}`
    if (key === this.reservedKey) return
    this.reservedKey = key
    this.reserved = [...this.reservedSets.values()].flat()
    // The library puts its logo in the lowest pane, 10 px from the left and the bottom.
    const logo = this.host.chart.chartElement().querySelector('#tv-attr-logo')
    if (logo && this.host.series.getPane().getHTMLElement()?.contains(logo))
      this.reserved.push({ x: 10, y: height - 29, w: 35, h: 19 })
  }

  // ---- the axis and the room beside it ----------------------------------------------------------

  private axisText(price: number): string {
    return Math.abs(price) > WHOLE_ABOVE ? whole.format(price) : this.host.format()(price)
  }

  /** The price scale's own numbers, without those a box would touch. */
  private readonly tickmarks = (prices: readonly number[]): string[] => {
    this.ensure()
    this.blanked = this.boxes
    const { height } = this.host.chart.paneSize(0)
    return prices.map((price) => {
      const y = this.host.series.priceToCoordinate(price)
      if (y !== null && height > 0 && (y < AXIS_EDGE || y > height - AXIS_EDGE)) return ''
      for (let i = 0; y !== null && i < this.column.length; i++) {
        const slot = this.column.slots[i]!
        if (Math.abs(y - (slot.y + slot.h / 2)) < BLANK) return ''
      }
      return this.axisText(price)
    })
  }

  private wantedWidth(): number {
    const { chart } = this.host
    const axis = chart.priceScale('right').width()
    const base = this.paneWidth + axis < COMPACT_WIDTH ? PHONE_AXIS_WIDTH : AXIS_WIDTH
    const most = Math.max(base, this.axisWidest + 10)
    // Never narrower than it has been: the axis would jump as the numbers change.
    return Math.max(most, axis, this.applied?.width ?? 0)
  }

  private needsAxis(): boolean {
    if (this.rows.length === 0) return this.applied !== null
    const applied = this.applied
    return (
      !applied ||
      this.axisVersion !== this.version ||
      applied.offset !== this.columnSize + 2 * EDGE ||
      applied.width < this.wantedWidth()
    )
  }

  /** After the frame: options may not be changed while the chart is drawing. */
  private schedule() {
    if (this.syncing || this.disposed) return
    this.syncing = true
    queueMicrotask(() => {
      this.syncing = false
      if (this.disposed) return
      this.ensure()
      this.syncAxis()
    })
  }

  private syncAxis() {
    const { chart, series } = this.host
    const wanted = this.attachedNow && this.rows.length > 0
    const before = this.applied
    if (!wanted && !before) return
    const stale = this.boxes !== this.blanked
    if (wanted && !this.needsAxis() && !stale) return

    const time = chart.timeScale()
    // A view scrolled back stays where it is when the room on the right changes.
    const range = time.scrollPosition() < 0 ? time.getVisibleLogicalRange() : null
    if (!wanted) {
      this.applied = null
      this.blanked = NaN
      // The library cannot unset this option, and pixels would win over the chart's offset in bars.
      delete (chart.options().timeScale as { rightOffsetPixels?: number }).rightOffsetPixels
      time.applyOptions({ rightOffset: before!.rightOffset })
      chart.applyOptions({ rightPriceScale: { minimumWidth: 0 } })
      series.applyOptions({ lastValueVisible: true })
      this.formatAxis((prices) => prices.map((p) => this.host.format()(p)))
    } else {
      const next = {
        offset: this.columnSize + 2 * EDGE,
        width: this.wantedWidth(),
        rightOffset: before?.rightOffset ?? time.options().rightOffset,
      }
      this.applied = next
      this.axisVersion = this.version
      if (next.width !== before?.width)
        chart.applyOptions({ rightPriceScale: { minimumWidth: next.width } })
      if (!before) series.applyOptions({ lastValueVisible: false })
      if (next.offset !== before?.offset) time.applyOptions({ rightOffsetPixels: next.offset })
      this.formatAxis(this.tickmarks)
    }
    if (range) time.setVisibleLogicalRange(range)
  }

  /** Gives the series a new formatter for the scale's numbers, which are then made again. */
  private formatAxis(tickmarksFormatter: (prices: readonly number[]) => string[]) {
    const { series } = this.host
    const format = series.options().priceFormat
    if (format.type === 'custom')
      series.applyOptions({ priceFormat: { ...format, tickmarksFormatter } })
  }

  // ---- drawing ----------------------------------------------------------------------------------

  /** A tone as a colour, made once per theme: the strings are built anew on every call. */
  private tone(tone: Tone, alpha = 1): string {
    const colors = this.host.colors()
    if (colors !== this.toneColors) {
      this.toneColors = colors
      this.tones.clear()
    }
    const key = `${tone}${alpha}`
    let color = this.tones.get(key)
    if (color === undefined) this.tones.set(key, (color = colors.tone(tone, alpha)))
    return color
  }

  private readonly lines: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => measured('labels:draw', () => this.drawLines(target)),
  }
  private readonly labels: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => measured('labels:draw', () => this.drawLabels(target)),
  }
  private readonly axis: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => measured('labels:draw', () => this.drawAxis(target)),
  }
  private readonly views: readonly IPrimitivePaneView[] = [
    { zOrder: () => 'normal', renderer: () => this.lines },
    { zOrder: () => 'top', renderer: () => this.labels },
  ]
  private readonly axisViews: readonly IPrimitivePaneView[] = [
    { zOrder: () => 'normal', renderer: () => this.axis },
  ]

  paneViews() {
    return this.views
  }

  priceAxisPaneViews() {
    return this.axisViews
  }

  private drawLines(target: DrawTarget) {
    const { series, chart } = this.host
    // Lines with no label of their own end left of every name.
    const free = Math.max(0, this.paneWidth - this.columnSize - 4 * EDGE)
    target.useMediaCoordinateSpace(({ context }) => {
      context.save()
      for (let i = 0; i < this.rows.length; i++) {
        const level = this.rows[i]!.members[0]!
        if (!level.line) continue
        const y = series.priceToCoordinate(level.price)
        if (y === null || y < 0 || y > this.paneHeight) continue
        const at = this.slotOf[i]!
        const end = at < 0 ? free : lineEnd(this.column.slots[at]!, this.paneWidth)
        const start =
          level.from === undefined
            ? 0
            : Math.max(0, chart.timeScale().logicalToCoordinate(level.from as Logical) ?? 0)
        if (start >= end) continue
        context.strokeStyle = this.tone(level.tone, level.kind === 'own' ? 1 : 0.75)
        context.lineWidth = level.lineWidth ?? 1
        context.setLineDash(DASHES[level.line])
        context.beginPath()
        context.moveTo(start, Math.round(y) + 0.5)
        context.lineTo(end, Math.round(y) + 0.5)
        context.stroke()
      }
      context.restore()
    })
  }

  private drawLabels(target: DrawTarget) {
    const colors = this.host.colors()
    const { column, paneWidth: width } = this
    const newest = this.host.newest()
    const newestX =
      newest === null
        ? null
        : this.host.chart.timeScale().logicalToCoordinate(newest as unknown as Logical)
    target.useMediaCoordinateSpace(({ context }) => {
      context.save()
      context.font = FONT
      context.textBaseline = 'middle'
      context.textAlign = 'left'

      // Scrolled back, candles run under the column: a plate keeps them behind the names.
      const left = width - EDGE - this.columnSize
      if (column.length > 0 && newestX !== null && newestX > left) {
        const first = column.slots[0]!
        const last = column.slots[column.length - 1]!
        context.globalAlpha = 0.85
        context.fillStyle = colors.background
        context.fillRect(
          left - GAP,
          first.y - GAP,
          width - left + GAP,
          last.y + last.h - first.y + 2 * GAP,
        )
        context.globalAlpha = 1
      }

      for (let i = 0; i < column.length; i++) {
        const slot = column.slots[i]!
        if (!slot.leader) continue
        const path = leaderPath(slot, width)
        context.strokeStyle = this.tone(this.rows[slot.row]!.members[0]!.tone, 0.9)
        context.lineWidth = 1
        context.beginPath()
        context.moveTo(path[0]!.x, path[0]!.y)
        for (let p = 1; p < path.length; p++) context.lineTo(path[p]!.x, path[p]!.y)
        context.stroke()
      }
      for (const { leader, label } of this.placedSpots) {
        if (!leader) continue
        context.strokeStyle = this.tone(label.tone, 0.6)
        context.lineWidth = 1
        context.beginPath()
        context.moveTo(leader.from.x, leader.from.y)
        context.lineTo(leader.to.x, leader.to.y)
        context.stroke()
      }

      const box = (x: number, y: number, w: number, h: number, radius: number, fill: string) => {
        context.beginPath()
        context.roundRect(x, y, w, h, radius)
        context.fillStyle = fill
        context.fill()
      }
      const stroke = (style: string, dash: number[] = [], lineWidth = 1) => {
        context.strokeStyle = style
        context.lineWidth = lineWidth
        context.setLineDash(dash)
        context.stroke()
        context.setLineDash([])
      }

      for (let i = 0; i < column.length; i++) {
        const slot = column.slots[i]!
        const { kind, tone } = this.rows[slot.row]!.members[0]!
        const own = kind === 'own'
        box(slot.x, slot.y, slot.w, slot.h, 4, own ? this.tone(tone) : colors.background)
        if (!own) stroke(this.tone(tone, OUTLINE[kind].alpha), OUTLINE[kind].dash)
        context.fillStyle = own ? colors.background : this.tone(tone)
        context.fillText(slot.text, slot.x + 7, slot.y + slot.h / 2 + 0.5)
      }

      for (const spot of this.placedSpots) {
        const { x, y, w, h, label } = spot
        const look = label.look ?? 'plate'
        const pill = look === 'pill' || look === 'hollow'
        let ink = this.tone(label.tone, look === 'faded' ? 0.75 : 1)
        box(x, y, w, h, pill ? h / 2 : 4, look === 'pill' ? ink : colors.background)
        if (look === 'pill') ink = colors.background
        else if (look === 'hollow') stroke(ink, [], 1.5)
        else if (look === 'outline') stroke(this.tone(label.tone, 0.7))
        context.fillStyle = ink
        context.fillText(spot.text, x + (w - this.measure(spot.text)) / 2, y + h / 2 + 0.5)
      }
      context.restore()
    })
  }

  private drawAxis(target: DrawTarget) {
    const colors = this.host.colors()
    target.useMediaCoordinateSpace(({ context, mediaSize }) => {
      context.save()
      context.font = FONT
      context.textBaseline = 'middle'
      context.textAlign = 'left'
      const width = mediaSize.width - 2
      for (let i = 0; i < this.column.length; i++) {
        const slot = this.column.slots[i]!
        const level = this.rows[slot.row]!.members[0]!
        const own = level.kind === 'own'
        // Square corners: a path for each box would cost more than all the rest of the axis.
        context.fillStyle = own ? this.tone(level.tone) : colors.background
        context.fillRect(1, slot.y, width, slot.h)
        if (!own) {
          context.fillStyle = this.tone(level.tone, 0.22)
          context.fillRect(1, slot.y, width, slot.h)
        }
        const text = this.axisTexts[slot.row]!
        context.fillStyle = own ? colors.background : this.tone(level.tone)
        const room = width - this.measure(text)
        context.fillText(text, Math.max(2, Math.min(8, room)), slot.y + slot.h / 2 + 0.5)
      }
      context.restore()
    })
  }

  // ---- hover and tap ----------------------------------------------------------------------------

  /** The label box at a point; a finger passes its reach, and is told how far it was. */
  hitTest(x: number, y: number, finger?: number) {
    let found: string | null = null
    let best = finger ?? REACH
    const consider = (box: Box, id: string) => {
      const off = Math.hypot(
        Math.max(box.x - x, 0, x - box.x - box.w),
        Math.max(box.y - y, 0, y - box.y - box.h),
      )
      if (off <= best && (found === null || off < best)) {
        found = id
        best = off
      }
    }
    for (let i = 0; i < this.column.length; i++) {
      const slot = this.column.slots[i]!
      consider(slot, this.rows[slot.row]!.members[0]!.id)
    }
    for (const spot of this.placedSpots) consider(spot, spot.label.id)
    return found === null
      ? null
      : {
          externalId: found as string,
          zOrder: 'top' as const,
          cursorStyle: 'pointer',
          hitTestPriority: 1,
          ...(finger === undefined ? {} : { distance: best }),
        }
  }
}
