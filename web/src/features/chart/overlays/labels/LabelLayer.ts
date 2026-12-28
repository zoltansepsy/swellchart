import type {
  IChartApi,
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesApi,
  ISeriesPrimitive,
  Logical,
} from 'lightweight-charts'

import type { Bar } from '@/features/chart/candles'
import { nearest, rectDistance, type TouchHit } from '@/features/chart/clickTarget'
import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import { onFontsLoaded } from '@/features/chart/fonts'
import { priceFormatter } from '@/lib/format'

import {
  COMPACT_WIDTH,
  EDGE,
  GAP,
  LOST,
  byName,
  columnBlocks,
  columnWidth,
  createColumn,
  isSmallPane,
  layoutColumn,
  layoutSpots,
  leaderPath,
  lineEnd,
  prepareLevels,
  type Column,
  type LevelRow,
  type Measure,
  type PlacedSpot,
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
/** The "+N more labels" button: its height and its place from the left and the bottom. */
const MORE_HEIGHT = 20
const MORE_LEFT = 8
/** How long the library's scroll to the newest bar takes. */
const END_MS = 400
/** How far, in px, the view may be from its resting place and still count as resting. */
const AT_REST = 3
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
  /** The logical index of a time (s); null without bars. */
  logical: (time: number) => number | null
  /** The newest bar's logical index. */
  newest: () => number | null
  /** The candle at a logical index. */
  bar: (index: number) => Bar | undefined
}

/** How near a level line a pointer has to be. */
const LINE_REACH = 4

const hitOf = (externalId: string, zOrder: 'top' | 'normal', distance: number): TouchHit => ({
  externalId,
  zOrder,
  cursorStyle: 'pointer',
  hitTestPriority: 1,
  distance,
})

type Label = LevelLabel | SpotLabel
const NONE: readonly Label[] = []

/**
 * Owns every label of the price pane: it places them together (`layout.ts`) and draws them, their
 * level lines and a box on the price axis for each level.
 *
 * Nothing about the chart changes until a layer asks for a label, and everything is put back when
 * the last label is gone. While there are level labels the axis has a fixed least width and shows
 * whole numbers above 10,000, its numbers near a box are left out, the last-price box is off (give
 * a "Price now" level; with a line of its own it replaces the library's price line) and there is
 * room for the column right of the newest candle.
 */
export class LabelLayer implements ISeriesPrimitive {
  private readonly host: LabelHost
  private readonly levelSets = new Map<string, readonly LevelLabel[]>()
  private readonly spotSets = new Map<string, readonly SpotLabel[]>()
  private readonly reservedSets = new Map<string, readonly Box[]>()
  private readonly listeners = new Set<() => void>()
  private readonly roomListeners = new Set<() => void>()
  private readonly widths = new Map<string, number>()
  private context: CanvasRenderingContext2D | null = null

  private attachedNow = false
  private disposed = false
  private requestUpdate: (() => void) | null = null
  private stopFonts: (() => void) | undefined
  /** Rises with every change of labels, colours, font or format. */
  private version = 0
  private preparedVersion = -1
  private rows: LevelRow[] = []
  private column: Column = createColumn(0)
  /** Which layer asked for each label. */
  private ownerOf = new Map<Label, string>()
  /**
   * What the last column layout decided, so that ticks do not flip it back and forth. Forgotten on
   * every other change, so that what shows never depends on the order things arrived in.
   */
  private readonly held = new Map<string, number>()
  private spots: SpotLabel[] = []
  private placedSpots: PlacedSpot[] = []
  /** Column labels, by slot, that gave their place to a name that must be read. */
  private pushed: ReadonlySet<number> = new Set()
  private lost: readonly Label[] = NONE
  /** Where the "+N more labels" button was when the listeners last heard. */
  private toldAt: number | null = null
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
  private logo: Box | null = null
  /** A small chart of the grid: axis boxes and wave numbers, no names. */
  private quiet = false
  /** The levels the head above a quiet chart names: only they and the price get an axis box. */
  private named: readonly number[] = []
  private more: Box | null = null
  private reservedKey = ''
  /** What the column was laid out from (0 to 6), and what only moves things sideways (7 to 9). */
  private readonly key = new Float64Array(10).fill(NaN)

  /** The prices the scale last asked numbers for, and what it got. */
  private tickPrices: number[] = []
  private tickTexts: string[] = []
  private syncing = false
  /** What the chart is changed to; null while it is as the controller made it. */
  private applied: {
    offset: number
    width: number
    base: number
    rightOffset: number
    priceLine: boolean
    formatter: (price: number) => string
  } | null = null
  private priceText: ((price: number) => string) | null = null
  /** Where the view was when the room on the right last changed: the chart moves it on painting. */
  private movedFrom: number | null = null
  /** Until when a scroll to the newest candle is under way. */
  private goingUntil = 0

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

  /** Only the boxes on the axis and the wave numbers: the other charts of the grid. */
  setQuiet(quiet: boolean) {
    if (quiet === this.quiet) return
    this.quiet = quiet
    this.changed()
  }

  /** What a quiet chart's head names, so that no figure on its axis stands without a name. */
  setNamed(prices: readonly number[]) {
    if (prices.join() === this.named.join()) return
    this.named = prices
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
    this.priceText = null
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
      this.columnSize = 0
      this.more = null
      this.held.clear()
      this.key.fill(NaN)
      this.report(NONE)
    }
    this.requestUpdate?.()
    if (this.attachedNow || this.applied) this.schedule()
  }

  get isQuiet(): boolean {
    return this.quiet
  }

  /** How many labels have no room. */
  get dropped(): number {
    return this.lost.length
  }

  /** The labels that have no room, for the list behind "+N more labels". */
  get droppedLabels(): readonly (LevelLabel | SpotLabel)[] {
    return this.lost
  }

  /** The room kept free for the "+N more labels" button, whether or not anything was dropped. */
  get moreBox(): Box | null {
    return this.more
  }

  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener)
    return () => void this.listeners.delete(listener)
  }

  private report(lost: readonly Label[]) {
    // Also when only the button's place moved, such as when a lower pane was opened.
    const at = this.more?.y ?? null
    const same =
      lost.length === this.lost.length && lost.every((label, i) => label === this.lost[i])
    if (same && (at === this.toldAt || lost.length === 0)) return
    this.lost = lost
    this.toldAt = at
    queueMicrotask(() => {
      for (const listener of this.listeners) listener()
    })
  }

  /** Hears every change of `room`. */
  onRoom(listener: () => void): () => void {
    this.roomListeners.add(listener)
    return () => void this.roomListeners.delete(listener)
  }

  /** The chart is going away: nothing may be touched any more. */
  dispose() {
    this.disposed = true
    this.listeners.clear()
    this.roomListeners.clear()
  }

  // ---- layout -----------------------------------------------------------------------------------

  attached({ requestUpdate }: { requestUpdate: () => void }) {
    this.requestUpdate = requestUpdate
    // A part of the web font can arrive with the first text that needs it, such as "≈".
    this.stopFonts = onFontsLoaded(() => this.remeasure())
  }

  detached() {
    this.stopFonts?.()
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
    const read = (i: number, value: number | null) => {
      const next = value ?? -1
      if (key[i] === next) return false
      key[i] = next
      return true
    }
    // Not `||`: every value is read, and the last group only moves things sideways.
    let other = read(0, this.version)
    other = read(1, width) || other
    other = read(2, height) || other
    let scale = read(3, series.coordinateToPrice(0))
    scale = read(4, series.coordinateToPrice(height / 2)) || scale
    scale = read(5, series.coordinateToPrice(height)) || scale
    const before = key[6]!
    const price = read(6, this.host.current())
    let sideways = read(7, time.logicalToCoordinate(0 as Logical))
    sideways = read(8, time.logicalToCoordinate(100 as Logical)) || sideways
    sideways = read(9, this.host.newest()) || sideways
    const column = other || scale || price
    // A tick is the price moving and nothing else but the scale following it.
    if (column && !(price && before >= 0 && !other && !sideways)) this.held.clear()
    if (column || sideways) this.layout(width, height, column)
  }

  private layout(width: number, height: number, vertical: boolean) {
    const { series } = this.host
    if (this.preparedVersion !== this.version) {
      this.preparedVersion = this.version
      this.ownerOf = new Map()
      const collect = <T extends Label>(sets: Map<string, readonly T[]>): T[] =>
        [...sets].flatMap(([owner, labels]) => {
          for (const label of labels) this.ownerOf.set(label, owner)
          return labels
        })
      this.rows = prepareLevels(collect(this.levelSets), this.host.format())
      this.axisTexts = this.rows.map((row) => this.axisText(row.price))
      this.axisWidest = this.axisTexts.reduce((w, t) => Math.max(w, Math.ceil(this.measure(t))), 0)
      this.columnFor = 0
      this.column = createColumn(this.rows.length)
      this.spots = collect(this.spotSets)
      if (this.quiet)
        this.spots = this.spots.filter((s) => s.look === 'pill' || s.look === 'hollow')
      this.reservedKey = ''
    }
    this.findReserved(width, height)
    this.paneWidth = width
    this.paneHeight = height
    if (width !== this.columnFor) {
      this.columnFor = width
      this.columnSize = this.quiet ? 0 : columnWidth(this.rows, width, this.measure)
    }
    if (vertical)
      layoutColumn(
        this.rows,
        {
          width,
          height,
          current: this.host.current(),
          toY: (price) => series.priceToCoordinate(price),
          measure: this.measure,
          reserved: this.reserved,
          logo: this.logo,
          held: this.held,
          column: this.columnSize,
        },
        this.column,
      )
    this.layoutMarks(width, height)
    if (this.needsAxis()) this.schedule()
  }

  /** The spot labels, around the column, and what has no room. */
  private layoutMarks(width: number, height: number) {
    const { column } = this
    let lost: Label[] | null = null
    // A quiet chart names no level, so none of them is missing.
    if (column.dropped > 0 && !this.quiet) {
      lost = []
      for (let i = 0; i < this.rows.length; i++)
        if (column.into[i] === LOST) lost.push(...this.rows[i]!.members)
    }
    if (this.spots.length === 0) {
      this.placedSpots = []
      this.pushed = new Set()
    } else {
      const blocks = this.quiet
        ? { taken: [], leaders: [], yielding: [] }
        : columnBlocks(this.rows, column, width)
      const taken: Box[] = [...this.reserved, ...blocks.taken]
      if (this.logo) taken.push(this.logo)
      const newest = this.host.newest()
      const x = newest === null ? null : this.x(newest)
      const { leaders, yielding } = blocks
      const spots = layoutSpots(this.spots, {
        width,
        height,
        measure: this.measure,
        taken,
        newest: x === null ? null : { x: x - CANDLE_COLUMN / 2, y: 0, w: CANDLE_COLUMN, h: height },
        leaders,
        yielding,
        covers: this.covers,
        levelsFolded: isSmallPane(width, height) && !this.quiet && this.column.dropped > 0,
      })
      this.placedSpots = spots.placed
      this.pushed = new Set(spots.pushed.map((i) => yielding[i]!.slot))
      for (const i of this.pushed) lost = [...(lost ?? []), ...this.slotMembers(i)]
      if (spots.lost.length > 0) lost = [...(lost ?? []), ...spots.lost]
    }
    this.report(lost ?? NONE)
  }

  private x(index: number): number | null {
    return this.host.chart.timeScale().logicalToCoordinate(index as Logical)
  }

  /** Whether a box would cover a candle. No allocations: it is asked for every place tried. */
  private readonly covers = (box: Box, bodyOnly: boolean): boolean => {
    const newest = this.host.newest()
    // The key holds the coordinates of bars 0 and 100: they give every other bar's.
    const zero = this.key[7]!
    const spacing = (this.key[8]! - zero) / 100
    if (newest === null || !(spacing > 0)) return false
    const half = Math.max(0.5, spacing * 0.4)
    const first = Math.max(0, Math.ceil((box.x - half - zero) / spacing))
    const last = Math.min(newest, Math.floor((box.x + box.w + half - zero) / spacing))
    // The box's edges as prices, once: asking the scale for every candle under it took most of a
    // layout when zoomed far out. A candle drawn is at least 1 px high.
    const { series } = this.host
    const high = series.coordinateToPrice(box.y)
    const low = series.coordinateToPrice(box.y + box.h)
    const under = series.coordinateToPrice(box.y - 1)
    if (high === null || low === null || under === null) return false
    const pixel = under - high
    for (let i = first; i <= last; i++) {
      const bar = this.host.bar(i)
      if (!bar) continue
      const top = bodyOnly ? Math.max(bar.open, bar.close) : bar.high
      const bottom = bodyOnly ? Math.min(bar.open, bar.close) : bar.low
      if (top > low && Math.min(bottom, top - pixel) < high) return true
    }
    return false
  }

  /** The layers' boxes and the library's logo (its licence asks for it to show). */
  private findReserved(width: number, height: number) {
    const key = `${width}x${height}`
    if (key === this.reservedKey) return
    this.reservedKey = key
    this.reserved = [...this.reservedSets.values()].flat()
    // The library puts its logo in the lowest pane, 10 px from the left and the bottom.
    const logo = this.host.chart.chartElement().querySelector('#tv-attr-logo')
    const here = logo && this.host.series.getPane().getHTMLElement()?.contains(logo)
    this.logo = here ? { x: 10, y: height - 29, w: 35, h: 19 } : null
    // Above the logo, or in the corner. Kept free always: a button that only took room once
    // something was dropped could drop more, and then less, on every tick.
    const y = (this.logo ? this.logo.y - GAP : height - EDGE) - MORE_HEIGHT
    const w = Math.ceil(this.measure('+99 more labels')) + 12
    this.more = y >= 0 ? { x: MORE_LEFT, y, w, h: MORE_HEIGHT } : null
    if (this.more) this.reserved.push(this.more)
  }

  // ---- the axis and the room beside it ----------------------------------------------------------

  private axisText(price: number): string {
    if (Math.abs(price) > WHOLE_ABOVE) return whole.format(price)
    this.priceText ??= this.host.format()
    return this.priceText(price)
  }

  /** The series' formatter while there are boxes: the library sizes the axis from it. */
  private readonly formatter = (price: number) => this.axisText(price)

  /** Whether the scale's number at a price would be cut or touched by a box. */
  private hidden(price: number, height: number): boolean {
    const y = this.host.series.priceToCoordinate(price)
    if (y === null) return false
    if (height > 0 && (y < AXIS_EDGE || y > height - AXIS_EDGE)) return true
    for (let i = 0; i < this.column.length; i++) {
      const slot = this.column.slots[i]!
      if (Math.abs(y - (slot.y + slot.h / 2)) < BLANK) return true
    }
    return false
  }

  /** The price scale's own numbers, without those a box would touch. */
  private readonly tickmarks = (prices: readonly number[]): string[] => {
    this.ensure()
    const { height } = this.host.chart.paneSize(0)
    this.tickPrices = prices.slice()
    this.tickTexts = prices.map((p) => (this.hidden(p, height) ? '' : this.axisText(p)))
    return this.tickTexts
  }

  /** Whether the boxes moved so that another of the scale's numbers has to go or may come back. */
  private staleTicks(): boolean {
    for (let i = 0; i < this.tickPrices.length; i++) {
      if (this.hidden(this.tickPrices[i]!, this.paneHeight) !== (this.tickTexts[i] === ''))
        return true
    }
    return false
  }

  private wanted() {
    const { chart } = this.host
    const axis = chart.priceScale('right').width()
    const base = this.paneWidth + axis < COMPACT_WIDTH ? PHONE_AXIS_WIDTH : AXIS_WIDTH
    // Never narrower than it has been: the axis would jump as the numbers change.
    const before = this.applied?.base === base ? this.applied.width : 0
    return {
      base,
      width: Math.max(base, this.axisWidest + 10, before),
      offset: this.columnSize + 2 * EDGE,
      // A "Price now" level with a line of its own takes the place of the library's price line.
      priceLine: this.rows.some((row) => row.members.some((m) => m.kind === 'price' && m.line)),
    }
  }

  private needsAxis(): boolean {
    if (this.rows.length === 0) return this.applied !== null
    const { applied } = this
    if (!applied) return true
    const format = this.host.series.options().priceFormat
    const next = this.wanted()
    return (
      applied.offset !== next.offset ||
      applied.width !== next.width ||
      applied.priceLine !== next.priceLine ||
      (format.type === 'custom' && format.formatter !== this.formatter) ||
      this.staleTicks()
    )
  }

  /** Pixels the price labels hold right of the newest candle; 0 without them. */
  get room(): number {
    return this.applied?.offset ?? 0
  }

  /** The time scale's right offset in bars while pixels hold it; null without labels. */
  restingOffset(): number | null {
    if (!this.applied) return null
    const zero = this.x(0)
    const one = this.x(100)
    if (zero === null || one === null || one <= zero) return null
    return this.applied.offset / ((one - zero) / 100)
  }

  /** Whether the labels hold the room on the right and the view is elsewhere. */
  get scrolledAway(): boolean {
    const resting = this.restingOffset()
    return resting !== null && !this.restsAt(resting)
  }

  /**
   * The newest candle back at its resting place, over the library's time for it. The library's
   * scroll goes to its own offset in bars, which is set to the resting place for the call.
   */
  goToNewest(animated: boolean) {
    const time = this.host.chart.timeScale()
    const resting = this.restingOffset()
    this.goingUntil = animated ? performance.now() + END_MS : 0
    if (!animated) time.scrollToPosition(resting ?? time.options().rightOffset, false)
    else if (resting === null) time.scrollToRealTime()
    else {
      const options = this.host.chart.options().timeScale
      const own = options.rightOffset
      options.rightOffset = resting
      time.scrollToRealTime()
      options.rightOffset = own
    }
  }

  /** The view was moved otherwise: there is no scroll to the newest candle to carry on. */
  stopGoing() {
    this.goingUntil = 0
  }

  private restsAt(offset: number): boolean {
    const at = this.host.chart.timeScale().scrollPosition()
    const zero = this.x(0)
    const one = this.x(100)
    // A view not moved yet still counts as resting.
    if (zero === null || one === null || at === this.movedFrom) return true
    return Math.abs(at - offset) * ((one - zero) / 100) <= AT_REST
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
    if (wanted ? !this.needsAxis() : !before) return

    const time = chart.timeScale()
    const size = wanted ? this.wanted() : null
    // Only a change of the room on the right moves the view; anything else leaves a scroll that
    // is under way alone. A view that rests there goes with the room, any other stays.
    const moves = size?.offset !== before?.offset
    const going = performance.now() < this.goingUntil
    let stays: number | null = null
    if (moves && !going) {
      const resting = before ? this.restingOffset() : time.options().rightOffset
      const at = time.scrollPosition()
      if (resting !== null && !this.restsAt(resting)) stays = at
      this.movedFrom = stays === null ? at : null
    }
    const format = series.options().priceFormat

    if (!size) {
      this.applied = null
      this.tickPrices = []
      // The library cannot unset this option, and pixels would win over the chart's offset in bars.
      delete (chart.options().timeScale as { rightOffsetPixels?: number }).rightOffsetPixels
      time.applyOptions({ rightOffset: before!.rightOffset })
      chart.applyOptions({ rightPriceScale: { minimumWidth: 0 } })
      series.applyOptions({ lastValueVisible: true, priceLineVisible: true })
      if (format.type === 'custom') {
        // The controller's formatter again, unless it has set a new one meanwhile.
        const formatter =
          format.formatter === this.formatter
            ? before!.formatter
            : (format.formatter as (price: number) => string)
        series.applyOptions({
          priceFormat: {
            ...format,
            formatter,
            // None, as before: the library then follows the formatter. `null`, because its
            // merge of options skips `undefined`.
            tickmarksFormatter: null as unknown as undefined,
          },
        })
      }
    } else {
      let formatter = before?.formatter ?? ((price: number) => this.host.format()(price))
      if (format.type === 'custom' && format.formatter !== this.formatter)
        formatter = format.formatter as (price: number) => string
      const next = {
        ...size,
        formatter,
        rightOffset: before?.rightOffset ?? time.options().rightOffset,
      }
      this.applied = next
      if (next.width !== before?.width)
        chart.applyOptions({ rightPriceScale: { minimumWidth: next.width } })
      if (!before) series.applyOptions({ lastValueVisible: false })
      if (next.priceLine !== (before?.priceLine ?? false))
        series.applyOptions({ priceLineVisible: !next.priceLine })
      if (next.offset !== before?.offset) time.applyOptions({ rightOffsetPixels: next.offset })
      // Makes the scale's numbers again, at the price of a full redraw: only when they changed.
      if (
        format.type === 'custom' &&
        (format.formatter !== this.formatter || this.staleTicks() || this.tickPrices.length === 0)
      )
        series.applyOptions({
          priceFormat: {
            ...format,
            formatter: this.formatter,
            tickmarksFormatter: this.tickmarks,
          },
        })
    }
    if (moves) for (const listener of this.roomListeners) listener()
    // A scroll to the newest candle that is under way goes on to the new resting place.
    if (moves && going) this.goToNewest(true)
    else if (stays !== null) time.scrollToPosition(stays, false)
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

  /** Where a level's line starts: at its time, or at the left edge. */
  private lineStart(level: LevelLabel): number {
    const logical = level.from === undefined ? null : this.host.logical(level.from)
    return logical === null ? 0 : Math.max(0, this.x(logical) ?? 0)
  }

  private drawLines(target: DrawTarget) {
    const { series } = this.host
    // Lines with no label of their own end left of every name.
    const free = Math.max(0, this.paneWidth - this.columnSize - 4 * EDGE)
    target.useMediaCoordinateSpace(({ context }) => {
      context.save()
      for (let i = 0; i < this.rows.length; i++) {
        const level = this.rows[i]!.members[0]!
        if (!level.line) continue
        const y = series.priceToCoordinate(level.price)
        if (y === null || y < 0 || y > this.paneHeight) continue
        const at = this.column.into[i]!
        const end =
          at < 0 || this.pushed.has(at) ? free : lineEnd(this.column.slots[at]!, this.paneWidth)
        const start = this.lineStart(level)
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
    const names = this.quiet ? 0 : column.length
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
      if (!this.quiet && newestX !== null && newestX > left) {
        context.globalAlpha = 0.85
        context.fillStyle = colors.background
        // One plate per group of labels, so that the candles between groups stay.
        let top = 0
        for (let i = 0; i < column.length; i++) {
          const slot = column.slots[i]!
          if (i === 0 || slot.y - column.slots[i - 1]!.y - column.slots[i - 1]!.h > 2 * GAP)
            top = slot.y - GAP
          const next = column.slots[i + 1]
          if (i + 1 < column.length && next!.y - slot.y - slot.h <= 2 * GAP) continue
          context.fillRect(left - GAP, top, width - left + GAP, slot.y + slot.h + GAP - top)
        }
        context.globalAlpha = 1
      }

      for (let i = 0; i < names; i++) {
        const slot = column.slots[i]!
        if (!slot.leader || this.pushed.has(i)) continue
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

      // Plain rectangles: a new rounded path for every box costs more than all else here. Only
      // the wave pills are paths.
      for (let i = 0; i < names; i++) {
        if (this.pushed.has(i)) continue
        const slot = column.slots[i]!
        const { kind, tone } = this.rows[slot.row]!.members[0]!
        const own = kind === 'own'
        context.fillStyle = own ? this.tone(tone) : colors.background
        context.fillRect(slot.x, slot.y, slot.w, slot.h)
        if (!own) {
          const { dash, alpha } = OUTLINE[kind]
          context.strokeStyle = this.tone(tone, alpha)
          context.lineWidth = 1
          if (dash.length) context.setLineDash(dash)
          context.strokeRect(slot.x, slot.y, slot.w, slot.h)
          if (dash.length) context.setLineDash([])
        }
        context.fillStyle = own ? colors.background : this.tone(tone)
        context.fillText(slot.text, slot.x + 7, slot.y + slot.h / 2 + 0.5)
      }

      for (const spot of this.placedSpots) {
        const { x, y, w, h, label } = spot
        const look = label.look ?? 'plate'
        let ink = this.tone(label.tone, look === 'faded' ? 0.75 : 1)
        context.fillStyle = look === 'pill' ? ink : colors.background
        if (look === 'pill' || look === 'hollow') {
          context.beginPath()
          context.roundRect(x, y, w, h, h / 2)
          context.fill()
          if (look === 'hollow') {
            context.strokeStyle = ink
            context.lineWidth = 1.5
            context.stroke()
          }
        } else {
          context.fillRect(x, y, w, h)
          if (look === 'outline') {
            context.strokeStyle = this.tone(label.tone, 0.7)
            context.lineWidth = 1
            context.strokeRect(x, y, w, h)
          }
        }
        if (look === 'pill') ink = colors.background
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
      const named = new Set(this.named.map((price) => this.axisText(price)))
      for (let i = 0; i < this.column.length; i++) {
        const slot = this.column.slots[i]!
        const row = this.rows[slot.row]!
        const level = row.members[0]!
        const unnamed =
          this.quiet &&
          !row.members.some((m) => m.kind === 'price') &&
          !named.has(this.axisTexts[slot.row]!)
        if (unnamed) continue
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

  /**
   * The label box or level line at a point. With an owner, that layer's member (null if nothing
   * there is its own). A finger passes its reach, and is told how far it was. A box under the
   * pointer wins over a line, a line over a box nearby.
   */
  hitTest(x: number, y: number, owner?: string, finger?: number): TouchHit | null {
    const hit = nearest([this.boxAt(x, y, owner, finger), this.lineAt(x, y, owner, finger)])
    if (hit === null || finger !== undefined) return hit
    // The library reads no distance.
    const { distance: _, ...plain } = hit
    return plain as TouchHit
  }

  /** Where the layout put a spot's name, or null when it found no room. */
  spotBox(id: string): Box | null {
    return this.placedSpots.find((spot) => spot.members.some((m) => m.id === id)) ?? null
  }

  private boxAt(x: number, y: number, owner?: string, finger?: number): TouchHit | null {
    let found: string | null = null
    let best = finger ?? REACH
    const distance = (box: Box) => rectDistance(x, y, box.x, box.y, box.x + box.w, box.y + box.h)
    const consider = (off: number, members: () => readonly Label[]) => {
      if (off > best || (found !== null && off >= best)) return
      const member = this.memberOf(members(), owner)
      if (!member) return
      found = member.id
      best = off
    }
    for (let i = 0; i < this.column.length && !this.quiet; i++) {
      const slot = this.column.slots[i]!
      if (!this.pushed.has(i)) consider(distance(slot), () => this.slotMembers(i))
    }
    for (const spot of this.placedSpots) consider(distance(spot), () => spot.members)
    return found === null ? null : hitOf(found, 'top', best)
  }

  /** The level lines, which run further than their names: the nearest within reach. */
  private lineAt(x: number, y: number, owner?: string, finger?: number): TouchHit | null {
    let found: string | null = null
    let best = finger ?? LINE_REACH
    for (const row of this.rows) {
      const level = row.members[0]!
      if (!level.line) continue
      const at = this.host.series.priceToCoordinate(level.price)
      if (at === null || at < 0 || at > this.paneHeight) continue
      const off = Math.abs(y - at)
      if (off > best || (found !== null && off >= best)) continue
      if (x < this.lineStart(level) - best) continue
      const member = this.memberOf(row.members, owner)
      if (!member) continue
      found = member.id
      best = off
    }
    return found === null ? null : hitOf(found, 'normal', best)
  }

  private memberOf(members: readonly Label[], owner?: string): Label | undefined {
    return owner === undefined ? members[0] : members.find((m) => this.ownerOf.get(m) === owner)
  }

  /** The levels a column label stands for, the best ranked first. */
  private slotMembers(slot: number): LevelLabel[] {
    return this.rows
      .filter((_, i) => this.column.into[i] === slot)
      .flatMap((row) => row.members)
      .sort(byName)
  }

  /** The ids of all labels drawn as one with this one, itself included. */
  membersOf(id: string): string[] {
    for (let i = 0; i < this.column.length; i++) {
      const members = this.slotMembers(i)
      if (members.some((m) => m.id === id)) return members.map((m) => m.id)
    }
    const spot = this.placedSpots.find((s) => s.members.some((m) => m.id === id))
    return spot ? spot.members.map((m) => m.id) : []
  }
}
