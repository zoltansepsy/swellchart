import {
  type AutoscaleInfo,
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  PriceScaleMode,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type MouseEventParams,
  type Logical,
  type Time,
  type TickMarkType,
  type UTCTimestamp,
} from 'lightweight-charts'
import { scaleRange } from '@/features/chart/scaleRange'
import type { StoreApi } from 'zustand/vanilla'

import { currentBarSpacing } from '@/features/chart/barSpacing'
import { NEAR_START_BARS, TF_SECONDS, type Bar } from '@/features/chart/candles'
import type { ChartState, Snapshot } from '@/features/chart/chartStore'
import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import { createCandleFeed, type FeedChange } from '@/features/chart/feed'
import { MacdState, RsiState } from '@/features/chart/indicators'
import type { ChartAction } from '@/features/chart/keyboard'
import { logicalToX } from '@/features/chart/logicalToX'
import { LabelLayer } from '@/features/chart/overlays/labels/LabelLayer'
import { PaneTitlePrimitive } from '@/features/chart/overlays/PaneTitlePrimitive'
import type { MarkSource } from '@/features/chart/overlays/marks'
import { createRegistry, type Registry } from '@/features/chart/overlays/registry'
import type { ReadoutEntry } from '@/features/chart/overlays/types'
import { describeBar } from '@/features/chart/readout'
import type { SummaryStats } from '@/features/chart/summary'
import { formatBarTime, formatTick, usesUtcDates } from '@/features/chart/timeFormat'
import type { Timeframe } from '@/lib/contract'
import { priceFormatter } from '@/lib/format'
import type { ChartPane } from '@/stores/ui'

const volumeTitle = (unit: string | undefined) => (unit ? `Volume, ${unit}` : 'Volume')

export interface InstrumentConfig {
  decimals: number
  tickSize: number
  timeframe: Timeframe
  /** What the volume counts, such as "BTC" or "contracts". */
  volumeUnit?: string
}

/** A crosshair move made by the user on one chart; `null` when it was cleared. */
export type UserCursorListener = (time: number | null, price: number | null) => void

export interface ControllerOptions {
  container: HTMLElement
  colors: ChartColors
  config: InstrumentConfig
  store: StoreApi<ChartState>
  /** Called when the view comes near the oldest loaded bar. */
  onNearStart: () => void
  /** Called with the sentence to announce when the keyboard reads a bar. */
  onAnnounce: (text: string) => void
}

/** A forming bar's volume, RSI and MACD are pushed at most this often (the candles always are). */
const TAIL_THROTTLE_MS = 5000
/** More changed bars than this are reloaded with `setData` instead of historical updates. */
const MAX_HISTORICAL_UPDATES = 64

const PANE = { price: 0, volume: 1, rsi: 2, macd: 3 } as const
const MAX_BAR_SPACING = 50
/** The library's own floor for a bar's width, and the lower one while a long span is shown. */
const MIN_BAR_SPACING = 0.5
export const SPAN_MIN_BAR_SPACING = 0.03
/** The empty room right of the newest bar, in bars, as at the start. */
const RIGHT_OFFSET = 4
/** The width of a bar on a chart nobody zoomed, in pixels. */
const BAR_SPACING = 7
const SUMMARY_BARS = 50
/** How many times' logical indexes are remembered. */
const LOGICALS_KEPT = 20_000

function candleItem(bar: Bar, colors: ChartColors) {
  if (!bar.spike) return bar
  return { ...bar, color: colors.warning, wickColor: colors.warning, borderColor: colors.warning }
}

function volumeItem(bar: Bar, colors: ChartColors) {
  return {
    time: bar.time,
    value: bar.volume,
    color: bar.close >= bar.open ? colors.bullFill : colors.bearFill,
  }
}

/**
 * The only code that drives Lightweight Charts: panes, series, feeding, colours, the crosshair
 * and the keyboard. React passes it data and reads the per-chart store; it never holds bars.
 * `destroy()` is idempotent (StrictMode mounts twice).
 */
export class ChartController {
  readonly chart: IChartApi
  readonly candles: ISeriesApi<'Candlestick'>
  readonly store: StoreApi<ChartState>
  readonly readoutSlots: Registry<string, ReadoutEntry> = createRegistry()
  readonly summaryLines: Registry<string, string> = createRegistry()
  readonly marks: Registry<string, MarkSource> = createRegistry()
  /** All labels of the price pane, placed together so that no two texts touch. */
  readonly labels: LabelLayer

  private readonly volume: ISeriesApi<'Histogram'>
  private readonly rsiLine: ISeriesApi<'Line'>
  private readonly macdHist: ISeriesApi<'Histogram'>
  private readonly macdLine: ISeriesApi<'Line'>
  private readonly signalLine: ISeriesApi<'Line'>
  private readonly feed = createCandleFeed()
  private readonly titles: PaneTitlePrimitive[] = []
  private colors: ChartColors
  private config: InstrumentConfig
  private panes: Record<ChartPane, boolean> = { volume: true, rsi: false, macd: false }
  private rsiState: RsiState | null = null
  private macdState: MacdState | null = null
  private legendBottom = 0
  private phoneScale = false
  private readonly bottomRows = new Map<string, () => number>()
  private compactVolume = false
  private folded = false
  /** Levels a layer wants in the phone's view under the same rule as the own ones. */
  private readonly phoneLevels = new Map<string, readonly number[]>()
  private ownLevels: readonly (number | null)[] = []
  /** While compact: whether volume is shown, and the height it was fitted to. */
  private volumeShown = false
  private fittedRoom = -1
  private appliedTop = -1
  private appliedBottom = 0.08
  /** Volume, RSI and MACD updates for the forming bar wait here (see `deferTail`). */
  private pendingFrom: number | null = null
  private pendingTimer: ReturnType<typeof setTimeout> | null = null
  private lastTailFlush = -Infinity
  private cursorTime: number | null = null
  private crosshairPrice: number | null = null
  private pending: MouseEventParams | null = null
  private hoveredNow: { id: string; x: number; y: number } | null = null
  private frame = 0
  /** The bar spacing a zoom press asked for, until the chart has drawn it. */
  private zoomAsked: number | null = null
  private zoomFrame = 0
  private destroyed = false
  private keyboardCursor = false
  private readonly userCursorListeners = new Set<UserCursorListener>()
  private userCursorShown = false
  /** A user move (it carries `sourceEvent`) is waiting in the frame's coalesced crosshair event. */
  private pendingUser = false
  private volumeTop = 0
  private hasOlder = true
  private hasData = false
  private dataKey: string | null = null
  private readonly onNearStart: () => void
  private readonly onAnnounce: (text: string) => void

  constructor(opts: ControllerOptions) {
    this.colors = opts.colors
    this.config = opts.config
    this.store = opts.store
    this.onNearStart = opts.onNearStart
    this.onAnnounce = opts.onAnnounce
    const c = opts.colors

    this.chart = createChart(opts.container, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: c.background },
        textColor: c.text,
        fontFamily: CHART_FONT,
        fontSize: 12,
        // Required by the Lightweight Charts licence (spec: Chart design).
        attributionLogo: true,
        panes: {
          enableResize: true,
          separatorColor: c.border,
          separatorHoverColor: c.tone('accent', 0.2),
        },
      },
      grid: { vertLines: { color: c.grid }, horzLines: { color: c.grid } },
      crosshair: this.crosshairOptions(c),
      // In a low pane the top number of a scale would be cut in half.
      rightPriceScale: { borderColor: c.border, entireTextOnly: true },
      timeScale: {
        borderColor: c.border,
        rightOffset: RIGHT_OFFSET,
        barSpacing: BAR_SPACING,
        enableConflation: true,
        timeVisible: !usesUtcDates(opts.config.timeframe),
        fixLeftEdge: false,
        tickMarkFormatter: (time: Time, type: TickMarkType) => this.tick(time as number, type),
      },
      localization: { timeFormatter: (time: number) => this.crosshairTime(time) },
    })

    this.candles = this.chart.addSeries(
      CandlestickSeries,
      {
        ...this.candleOptions(c),
        priceFormat: this.priceFormat(),
        lastValueVisible: true,
        priceLineVisible: true,
        priceLineStyle: LineStyle.Dotted,
      },
      PANE.price,
    )
    this.candles.priceScale().applyOptions({ scaleMargins: { top: 0.18, bottom: 0.08 } })

    this.volume = this.chart.addSeries(
      HistogramSeries,
      { priceFormat: { type: 'volume' }, lastValueVisible: false, priceLineVisible: false },
      PANE.volume,
    )
    this.rsiLine = this.chart.addSeries(
      LineSeries,
      {
        color: c.indicator,
        lineWidth: 1,
        lastValueVisible: false,
        priceLineVisible: false,
        priceFormat: { type: 'price', precision: 2, minMove: 0.01 },
        autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
      },
      PANE.rsi,
    )
    // Small margins keep the axis within 0 to 100 (the default 20% reads up to 120).
    this.rsiLine.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.06 } })
    for (const price of [70, 30]) {
      this.rsiLine.createPriceLine({
        price,
        color: c.guide,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: false,
        title: '',
      })
    }
    this.macdHist = this.chart.addSeries(
      HistogramSeries,
      {
        lastValueVisible: false,
        priceLineVisible: false,
        priceFormat: this.macdFormat(),
      },
      PANE.macd,
    )
    this.macdHist.priceScale().applyOptions({ scaleMargins: { top: 0.12, bottom: 0.16 } })
    this.macdLine = this.chart.addSeries(
      LineSeries,
      {
        color: c.indicator,
        lineWidth: 1,
        lastValueVisible: false,
        priceLineVisible: false,
        priceFormat: this.macdFormat(),
      },
      PANE.macd,
    )
    this.signalLine = this.chart.addSeries(
      LineSeries,
      {
        color: c.indicatorSignal,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        lastValueVisible: false,
        priceLineVisible: false,
        priceFormat: this.macdFormat(),
      },
      PANE.macd,
    )

    const panes = this.chart.panes()
    panes[PANE.price]?.setStretchFactor(3)
    for (const [index, text] of [
      [PANE.volume, volumeTitle(this.config.volumeUnit)],
      [PANE.rsi, 'RSI, 0 to 100'],
      [PANE.macd, 'MACD: line, signal, difference'],
    ] as const) {
      const pane = panes[index]
      if (!pane) continue
      pane.setStretchFactor(1)
      const title = new PaneTitlePrimitive(text, c.text)
      this.titles.push(title)
      pane.attachPrimitive(title)
    }
    // The price pane's height changes with the window and with separator drags; the top margin
    // is a fraction of it, so it is re-derived whenever the pane is laid out again.
    panes[PANE.price]?.attachPrimitive({
      paneViews: () => [],
      updateAllViews: () => {
        this.applyTopMargin()
        this.fitVolume()
        this.clearVolumeTitle()
      },
    })
    this.applyPaneVisibility()

    // Attaches itself when a layer first asks for a label.
    this.labels = new LabelLayer({
      chart: this.chart,
      series: this.candles,
      colors: () => this.colors,
      format: () => {
        const format = priceFormatter(this.config.decimals)
        return (price) => format.format(price)
      },
      current: () => this.lastClose,
      logical: (time) => this.timeToLogical(time),
      newest: () => (this.feed.data().length > 0 ? this.feed.data().length - 1 : null),
      bar: (index) => this.feed.data()[index],
    })

    this.chart.subscribeCrosshairMove(this.onCrosshair)
    this.chart.timeScale().subscribeVisibleLogicalRangeChange(this.onRange)
  }

  // ---- options -------------------------------------------------------------------------------

  private crosshairOptions(c: ChartColors) {
    const line = { color: c.crosshair, labelBackgroundColor: c.crosshairLabel }
    return { mode: CrosshairMode.Normal, vertLine: line, horzLine: line }
  }

  private candleOptions(c: ChartColors) {
    return {
      upColor: c.bull,
      downColor: c.bear,
      wickUpColor: c.bull,
      wickDownColor: c.bear,
      borderVisible: false,
    }
  }

  private priceFormat() {
    const format = priceFormatter(this.config.decimals)
    return {
      type: 'custom' as const,
      minMove: this.config.tickSize,
      formatter: (price: number) => format.format(price),
    }
  }

  private macdFormat() {
    return {
      type: 'price' as const,
      precision: Math.max(2, this.config.decimals),
      minMove: Math.pow(10, -Math.max(2, this.config.decimals)),
    }
  }

  private tick(time: number, type: TickMarkType): string {
    return formatTick(time, type, this.config.timeframe)
  }

  private crosshairTime(time: number): string {
    return formatBarTime(time, this.config.timeframe)
  }

  // ---- configuration -------------------------------------------------------------------------

  /** A different instrument or timeframe: formats and the time axis follow. */
  configure(config: InstrumentConfig) {
    const old = this.config
    this.config = config
    this.titles[0]?.setText(volumeTitle(config.volumeUnit))
    if (config.decimals !== old.decimals || config.tickSize !== old.tickSize) {
      this.candles.applyOptions({ priceFormat: this.priceFormat() })
      for (const s of [this.macdHist, this.macdLine, this.signalLine]) {
        s.applyOptions({ priceFormat: this.macdFormat() })
      }
      this.labels.invalidate()
    }
    if (config.timeframe !== old.timeframe) {
      this.chart.applyOptions({
        timeScale: { timeVisible: !usesUtcDates(config.timeframe) },
      })
    }
  }

  /** Whether older bars can still be loaded (false at the start of history or the bar cap). */
  get canLoadOlder(): boolean {
    return this.hasOlder
  }

  setHasOlder(hasOlder: boolean) {
    this.hasOlder = hasOlder
    this.chart.timeScale().applyOptions({ fixLeftEdge: !hasOlder })
  }

  applyColors(colors: ChartColors) {
    if (this.destroyed) return
    this.colors = colors
    this.chart.applyOptions({
      layout: {
        background: { type: ColorType.Solid, color: colors.background },
        textColor: colors.text,
        panes: {
          enableResize: true,
          separatorColor: colors.border,
          separatorHoverColor: colors.tone('accent', 0.2),
        },
      },
      grid: { vertLines: { color: colors.grid }, horzLines: { color: colors.grid } },
      crosshair: this.crosshairOptions(colors),
      rightPriceScale: { borderColor: colors.border },
      timeScale: { borderColor: colors.border },
    })
    this.candles.applyOptions(this.candleOptions(colors))
    this.rsiLine.applyOptions({ color: colors.indicator })
    for (const line of this.rsiLine.priceLines()) line.applyOptions({ color: colors.guide })
    this.macdLine.applyOptions({ color: colors.indicator })
    this.signalLine.applyOptions({ color: colors.indicatorSignal })
    for (const title of this.titles) title.applyColors(colors)
    this.labels.invalidate()
    // Per-item colours depend on the theme.
    if (this.hasData) {
      this.setCandleData()
      if (this.panes.volume) this.setVolumeData()
      if (this.panes.macd) this.setMacdData()
    }
  }

  /**
   * Re-measures the canvas text once the real font has loaded. The library keeps its measured
   * text widths until the font string changes, so the same stack is given with one more
   * fallback: applying the same string again would keep the widths of the fallback font, and a
   * price-scale tag would be cut off.
   */
  reapplyFont() {
    if (this.destroyed) return
    this.chart.applyOptions({ layout: { fontFamily: `${CHART_FONT}, monospace` } })
    this.labels.remeasure()
  }

  /** A logarithmic price scale, or the usual linear one. */
  setLogScale(on: boolean) {
    this.candles
      .priceScale()
      .applyOptions({ mode: on ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal })
  }

  // ---- a long span ---------------------------------------------------------------------------

  /** The loaded bars, oldest first. */
  get loadedBars(): readonly Bar[] {
    return this.feed.data()
  }

  /** The width bars are drawn in, without the price axis. */
  get plotWidth(): number {
    return this.chart.timeScale().width()
  }

  get barSpacing(): number {
    return currentBarSpacing(this.chart)
  }

  /** One older page, as scrolling to the start of the loaded bars asks for it. */
  loadOlderBars() {
    if (this.hasOlder) this.onNearStart()
  }

  /** Shows the bars from one logical index to another, zoomed out as far as that takes. */
  showSpan(from: number, to: number) {
    const time = this.chart.timeScale()
    time.applyOptions({ minBarSpacing: SPAN_MIN_BAR_SPACING })
    this.candles.priceScale().setAutoScale(true)
    time.setVisibleLogicalRange({ from, to })
  }

  /** `showLatest` gave this chart a zoom of its own, which the next dataset must not inherit. */
  private zoomBorrowed = false

  /** Back from a long span: the zoom it had, at the newest bar. */
  showLatest(barSpacing: number) {
    const time = this.chart.timeScale()
    time.applyOptions({
      minBarSpacing: MIN_BAR_SPACING,
      barSpacing: Math.min(MAX_BAR_SPACING, Math.max(MIN_BAR_SPACING, barSpacing)),
    })
    this.zoomBorrowed = true
    this.candles.priceScale().setAutoScale(true)
    // Where the labels rest it: in bars, the newest candle would stand under them.
    this.labels.goToNewest(false)
  }

  /**
   * The height, from the top of the chart, below which something lies over the price pane: the
   * candles keep above it. Null: nothing does.
   */
  setFooterTop(top: number | null) {
    if (top === this.footerTop) return
    this.footerTop = top
    this.applyTopMargin()
  }

  private footerTop: number | null = null

  // ---- panes ---------------------------------------------------------------------------------

  setPanes(panes: Record<ChartPane, boolean>) {
    const before = this.panes
    this.panes = panes
    this.applyPaneVisibility()
    // Pane heights change: the price scale's top margin follows on the next frame.
    requestAnimationFrame(() => this.applyTopMargin())
    if (!this.hasData) return
    if (panes.volume && !before.volume) this.setVolumeData()
    if (panes.rsi && !before.rsi) {
      this.updateRsi(0)
      this.setRsiData()
    }
    if (panes.macd && !before.macd) {
      this.updateMacd(0)
      this.setMacdData()
    }
    if (!panes.volume) this.volume.setData([])
    if (!panes.rsi) {
      this.rsiLine.setData([])
      this.rsiState = null
    }
    if (!panes.macd) {
      for (const s of [this.macdHist, this.macdLine, this.signalLine]) s.setData([])
      this.macdState = null
    }
    this.refreshSnapshots()
  }

  /** The highest price of the loaded candles, and whether any of them is a spike. */
  widest(): { high: number; spike: boolean } {
    let high = 0
    let spike = false
    for (const bar of this.feed.data()) {
      high = Math.max(high, bar.high)
      spike ||= bar.spike
    }
    return { high, spike }
  }

  /**
   * The legend's bottom edge in pixels, from the top of the chart. The price scale's top margin
   * follows it, so the newest candles are never under the legend (a phone's legend is up to four
   * lines tall).
   */
  setLegendBottom(px: number) {
    this.legendBottom = px
    this.applyTopMargin()
  }

  /**
   * The phone's price scale: the visible candles, and of `wanted` what leaves them most of the
   * height (see `scaleRange`), with fixed room above and below. null: the usual scale.
   */
  setPhoneScale(wanted: readonly (number | null)[] | null) {
    if (this.destroyed) return
    this.phoneScale = wanted !== null
    this.ownLevels = wanted ?? []
    this.appliedTop = -1
    this.candles.applyOptions({
      autoscaleInfoProvider:
        wanted === null
          ? undefined
          : (original: () => AutoscaleInfo | null) => {
              const found = original()
              if (!found?.priceRange) return found
              const { minValue, maxValue } = found.priceRange
              const log = this.candles.priceScale().options().mode === PriceScaleMode.Logarithmic
              const levels = [...this.ownLevels, ...[...this.phoneLevels.values()].flat()]
              const range = scaleRange({ min: minValue, max: maxValue }, levels, [], log)
              return {
                priceRange: { minValue: range.min, maxValue: range.max },
                margins: {
                  above: 30,
                  below: Math.max(34, ...[...this.bottomRows.values()].map((row) => row())),
                },
              }
            },
    })
    if (this.phoneScale) {
      this.candles.priceScale().applyOptions({ scaleMargins: { top: 0, bottom: 0 } })
    } else this.applyTopMargin()
  }

  /**
   * What a layer's names along the bottom of the price pane need now, in pixels: 0 with none in
   * view. The phone's scale leaves that free of candles. null: the layer is gone.
   */
  setBottomRow(owner: string, height: (() => number) | null) {
    if (this.destroyed) return
    if (height) this.bottomRows.set(owner, height)
    else this.bottomRows.delete(owner)
    // Any option of the series makes the scale ask again.
    if (this.phoneScale) this.candles.applyOptions({})
  }

  /** A layer's levels for the phone's scale (a selected plan's). null: the layer is gone. */
  setPhoneLevels(owner: string, prices: readonly number[] | null) {
    if (this.destroyed) return
    if (prices) this.phoneLevels.set(owner, prices)
    else this.phoneLevels.delete(owner)
    if (this.phoneScale) this.candles.applyOptions({})
  }

  /**
   * A low phone screen with much to show under it: the RSI and MACD panes give their room to the
   * candles, and their values stand in one line. Both stay computed and switched on.
   */
  setFoldedIndicators(on: boolean) {
    if (this.destroyed || on === this.folded) return
    this.folded = on
    this.applyPaneVisibility()
  }

  /**
   * A low phone screen: volume is 48 px, and is closed while the price pane would still be under
   * 240 px. The setting of the volume pane stays as it is.
   */
  setCompactVolume(on: boolean) {
    if (this.destroyed || on === this.compactVolume) return
    this.compactVolume = on
    // In a low pane the library's logo, bottom left, would lie over the volume title.
    this.titles[0]?.setRight(on)
    this.applyPaneVisibility()
    if (on) return this.fitVolume()
    const panes = this.chart.panes()
    panes[PANE.price]?.setStretchFactor(3)
    panes[PANE.volume]?.setStretchFactor(1)
  }

  private fitVolume() {
    if (this.destroyed || !this.compactVolume || !this.panes.volume) return
    // The panes' own heights: `paneSize` throws for a pane that is not drawn yet.
    const panes = this.chart.panes()
    const price = panes[PANE.price]?.getHeight() ?? 0
    if (price <= 0) return
    const room = price + (this.volumeShown ? (panes[PANE.volume]?.getHeight() ?? 0) : 0)
    // Showing and hiding the pane moves its separator, a pixel or two: not a new fit.
    if (Math.abs(room - this.fittedRoom) <= 4) return
    this.fittedRoom = room
    this.volumeShown = room - 48 >= 240
    const pane = panes[PANE.volume]
    pane?.setVisible(this.volumeShown)
    if (this.volumeShown) pane?.setHeight(48)
  }

  /** The volume pane's title stands in its top 20 px: no bar reaches into them. */
  private clearVolumeTitle() {
    if (this.destroyed) return
    // `paneSize` throws for a pane that is not drawn yet.
    const height = this.chart.panes()[PANE.volume]?.getHeight() ?? 0
    if (height <= 0) return
    const top = Math.min(0.6, Math.max(0.2, 20 / height))
    if (Math.abs(top - this.volumeTop) < 0.005) return
    this.volumeTop = top
    this.volume.priceScale().applyOptions({ scaleMargins: { top, bottom: 0 } })
  }

  private applyTopMargin() {
    if (this.destroyed || this.phoneScale) return
    const height = this.chart.paneSize(PANE.price).height
    if (height <= 0) return
    const top = this.legendBottom > 0 ? (this.legendBottom + 8) / height : 0.18
    const clamped = Math.min(0.6, Math.max(0.1, top))
    const footer = this.footerTop === null ? 0 : (height - this.footerTop + 8) / height
    const bottom = Math.min(0.35, Math.max(0.08, footer))
    // Applying options re-lays the pane out, which calls this again: stop when nothing changed.
    if (Math.abs(clamped - this.appliedTop) + Math.abs(bottom - this.appliedBottom) < 0.0005) return
    this.appliedTop = clamped
    this.appliedBottom = bottom
    this.candles.priceScale().applyOptions({ scaleMargins: { top: clamped, bottom } })
  }

  private applyPaneVisibility() {
    const panes = this.chart.panes()
    panes[PANE.volume]?.setVisible(this.panes.volume)
    panes[PANE.rsi]?.setVisible(this.panes.rsi && !this.folded)
    panes[PANE.macd]?.setVisible(this.panes.macd && !this.folded)
    this.volumeShown = this.panes.volume
    this.fittedRoom = -1
  }

  // ---- data ----------------------------------------------------------------------------------

  /** Pushes the merged data; only what changed reaches the series. */
  setData(key: string, history: readonly Bar[], tail: readonly Bar[]) {
    if (this.destroyed) return
    const change = this.feed.sync(key, history, tail)
    if (change.kind === 'none') return
    this.dataKey = key
    if (change.kind === 'full') this.applyFull(change)
    else this.applyPatch(change)
    this.hasData = this.feed.data().length > 0
    this.refreshSnapshots()
  }

  private applyFull(change: Extract<FeedChange, { kind: 'full' }>) {
    if (change.keyChanged) this.cursorTime = null
    this.labels.invalidate()
    this.cancelPending()
    this.setCandleData()
    if (this.panes.volume) this.setVolumeData()
    if (this.panes.rsi) {
      this.updateRsi(0)
      this.setRsiData()
    }
    if (this.panes.macd) {
      this.updateMacd(0)
      this.setMacdData()
    }
    if (change.keyChanged) {
      this.chart.timeScale().applyOptions({
        minBarSpacing: MIN_BAR_SPACING,
        ...(this.zoomBorrowed && { barSpacing: BAR_SPACING }),
      })
      this.zoomBorrowed = false
      this.chart.timeScale().resetTimeScale()
      this.candles.priceScale().setAutoScale(true)
    }
    this.checkNearStart()
  }

  /**
   * A patch updates the last bar and appends new ones with `update`; only the candles are pushed
   * on a tick of the forming bar, the other series wait (`deferTail`). A change to an older bar
   * (a stored bar replacing a streamed one, about once per bar close) is a historical update
   * while the chart is not conflating, and reloads the affected series while it is:
   * `update(…, true)` throws once bar spacing is under 1/devicePixelRatio.
   */
  private applyPatch(change: Extract<FeedChange, { kind: 'patch' }>) {
    const data = this.feed.data()
    const { changed, appendedFrom, oldLength } = change
    const older = changed.some((i) => i < oldLength - 1)
    // A name must not stay on a candle whose high or low changed.
    if (older) this.labels.invalidate()
    const from = Math.min(changed[0] ?? Infinity, appendedFrom ?? Infinity)
    // The indicator state is always kept current; only the series updates are deferred.
    if (this.panes.rsi) this.updateRsi(from)
    if (this.panes.macd) this.updateMacd(from)
    const indices = [...changed]
    if (appendedFrom !== null) for (let i = appendedFrom; i < data.length; i++) indices.push(i)

    if (older && this.conflating()) {
      this.cancelPending()
      this.setCandleData()
      if (this.panes.volume) this.setVolumeData()
      if (this.panes.rsi) this.setRsiData()
      if (this.panes.macd) this.setMacdData()
      return
    }
    for (const i of indices) {
      const bar = data[i]
      // Only a bar the series already has can be updated historically; appended ones are new.
      if (bar) this.candles.update(candleItem(bar, this.colors), older && i < oldLength)
    }
    if (!older && appendedFrom === null) {
      this.deferTail(from)
      return
    }
    // A bar closed or an older bar changed: bring the other series up to date now.
    this.pendingFrom = Math.min(this.pendingFrom ?? Infinity, from)
    this.flushTail(older, oldLength)
  }

  /** True while the chart draws under 1 px a bar on a physical pixel: no historical updates. */
  private conflating(): boolean {
    return currentBarSpacing(this.chart) < 1 / (globalThis.devicePixelRatio || 1)
  }

  /** Volume, RSI and MACD take a forming bar's ticks at most every `TAIL_THROTTLE_MS`. */
  private deferTail(from: number) {
    if (!this.panes.volume && !this.panes.rsi && !this.panes.macd) return
    this.pendingFrom = Math.min(this.pendingFrom ?? Infinity, from)
    const wait = this.lastTailFlush + TAIL_THROTTLE_MS - performance.now()
    if (wait <= 0) {
      this.flushTail(false, Infinity)
    } else if (this.pendingTimer === null) {
      this.pendingTimer = setTimeout(() => {
        this.pendingTimer = null
        if (!this.destroyed) this.flushTail(false, Infinity)
      }, wait)
    }
  }

  private cancelPending() {
    if (this.pendingTimer !== null) clearTimeout(this.pendingTimer)
    this.pendingTimer = null
    this.pendingFrom = null
  }

  /** Pushes the bars from `pendingFrom` on to volume, RSI and MACD. */
  private flushTail(historical: boolean, oldLength: number) {
    const from = this.pendingFrom
    this.cancelPending()
    if (from === null || !Number.isFinite(from)) return
    this.lastTailFlush = performance.now()
    const data = this.feed.data()
    // Far more bars than a bar close can move: a reload is cheaper than that many updates.
    const reload = historical && data.length - from > MAX_HISTORICAL_UPDATES
    if (this.panes.volume) {
      if (reload) this.setVolumeData()
      else
        for (let i = from; i < data.length; i++) {
          const bar = data[i]
          if (bar) this.volume.update(volumeItem(bar, this.colors), historical && i < oldLength)
        }
    }
    if (this.panes.rsi) {
      if (reload) this.setRsiData()
      else for (let i = from; i < data.length; i++) this.updateRsiAt(i, historical && i < oldLength)
    }
    if (this.panes.macd) {
      if (reload) this.setMacdData()
      else
        for (let i = from; i < data.length; i++) this.updateMacdAt(i, historical && i < oldLength)
    }
  }

  private setCandleData() {
    const data = this.feed.data()
    const colors = this.colors
    this.candles.setData(data.map((b) => candleItem(b, colors)))
  }

  private setVolumeData() {
    const colors = this.colors
    this.volume.setData(this.feed.data().map((b) => volumeItem(b, colors)))
  }

  /** Recomputes RSI from bar `from` on (everything when the state is new). */
  private updateRsi(from: number) {
    const data = this.feed.data()
    const close = (i: number) => data[i]!.close
    if (!this.rsiState) {
      this.rsiState = new RsiState()
      from = 0
    }
    this.rsiState.update(close, data.length, from)
  }

  private updateMacd(from: number) {
    const data = this.feed.data()
    const close = (i: number) => data[i]!.close
    if (!this.macdState) {
      this.macdState = new MacdState()
      from = 0
    }
    this.macdState.update(close, data.length, from)
  }

  private setRsiData() {
    const data = this.feed.data()
    const values = this.rsiState?.values
    if (!values) return
    const out: { time: UTCTimestamp; value: number }[] = []
    for (let i = 0; i < data.length; i++) {
      const v = values[i]!
      if (!Number.isNaN(v)) out.push({ time: data[i]!.time, value: v })
    }
    this.rsiLine.setData(out)
  }

  private setMacdData() {
    const data = this.feed.data()
    const m = this.macdState
    if (!m) return
    const line: { time: UTCTimestamp; value: number }[] = []
    const signal: { time: UTCTimestamp; value: number }[] = []
    const hist: { time: UTCTimestamp; value: number; color: string }[] = []
    for (let i = 0; i < data.length; i++) {
      const time = data[i]!.time
      if (!Number.isNaN(m.macd[i]!)) line.push({ time, value: m.macd[i]! })
      if (!Number.isNaN(m.signal[i]!)) signal.push({ time, value: m.signal[i]! })
      const h = m.hist[i]!
      if (!Number.isNaN(h)) {
        hist.push({ time, value: h, color: h >= 0 ? this.colors.bullFill : this.colors.bearFill })
      }
    }
    this.macdLine.setData(line)
    this.signalLine.setData(signal)
    this.macdHist.setData(hist)
  }

  private updateRsiAt(index: number, historical = false) {
    const time = this.feed.data()[index]?.time
    const v = this.rsiState?.values[index]
    if (time !== undefined && v !== undefined && !Number.isNaN(v)) {
      this.rsiLine.update({ time, value: v }, historical)
    }
  }

  private updateMacdAt(index: number, historical = false) {
    const time = this.feed.data()[index]?.time
    const m = this.macdState
    if (time === undefined || !m) return
    if (!Number.isNaN(m.macd[index]!))
      this.macdLine.update({ time, value: m.macd[index]! }, historical)
    if (!Number.isNaN(m.signal[index]!))
      this.signalLine.update({ time, value: m.signal[index]! }, historical)
    const h = m.hist[index]!
    if (!Number.isNaN(h)) {
      this.macdHist.update(
        { time, value: h, color: h >= 0 ? this.colors.bullFill : this.colors.bearFill },
        historical,
      )
    }
  }

  // ---- snapshots and crosshair ---------------------------------------------------------------

  private snapshotAt(index: number): Snapshot | null {
    const data = this.feed.data()
    const bar = data[index]
    if (!bar) return null
    const m = this.macdState
    const r = this.rsiState?.values[index]
    const mv = m?.macd[index]
    const sv = m?.signal[index]
    const hv = m?.hist[index]
    return {
      index,
      bar,
      prevClose: data[index - 1]?.close ?? null,
      rsi: r !== undefined && !Number.isNaN(r) ? r : null,
      macd:
        m && mv !== undefined && sv !== undefined && hv !== undefined && !Number.isNaN(sv)
          ? { macd: mv, signal: sv, hist: hv }
          : null,
    }
  }

  private indexOfTime(time: number): number {
    const data = this.feed.data()
    let lo = 0
    let hi = data.length - 1
    while (lo <= hi) {
      const mid = (lo + hi) >> 1
      const t = data[mid]!.time
      if (t === time) return mid
      if (t < time) lo = mid + 1
      else hi = mid - 1
    }
    return -1
  }

  /** The bar containing `time`: the last bar that opens at or before it, or -1. */
  private indexAtOrBefore(time: number): number {
    const data = this.feed.data()
    let lo = 0
    let hi = data.length - 1
    let found = -1
    while (lo <= hi) {
      const mid = (lo + hi) >> 1
      if (data[mid]!.time <= time) {
        found = mid
        lo = mid + 1
      } else hi = mid - 1
    }
    return found
  }

  private stats(): SummaryStats | null {
    const data = this.feed.data()
    const last = data[data.length - 1]
    const first = data[0]
    if (!last || !first) return null
    let low = Infinity
    let high = -Infinity
    for (let i = Math.max(0, data.length - SUMMARY_BARS); i < data.length; i++) {
      low = Math.min(low, data[i]!.low)
      high = Math.max(high, data[i]!.high)
    }
    return {
      count: data.length,
      firstTime: first.time,
      lastTime: last.time,
      lastClose: last.close,
      prevClose: data[data.length - 2]?.close ?? null,
      low,
      high,
    }
  }

  private refreshSnapshots() {
    const data = this.feed.data()
    const crosshairIndex = this.cursorTime === null ? -1 : this.indexOfTime(this.cursorTime)
    this.store.setState({
      dataKey: this.dataKey,
      latest: this.snapshotAt(data.length - 1),
      crosshair: crosshairIndex >= 0 ? this.snapshotAt(crosshairIndex) : null,
      crosshairPrice: crosshairIndex >= 0 ? this.crosshairPrice : null,
      stats: this.stats(),
    })
  }

  private readonly onCrosshair = (param: MouseEventParams) => {
    this.pending = param
    // Lightweight Charts also re-fires crosshairMove after model updates, with a point but no
    // `sourceEvent`; only a move that carries one is the user's. Remember it across the frame's
    // coalescing, so a later re-fire cannot hide it.
    this.pendingUser = this.pendingUser || param.sourceEvent !== undefined
    if (this.frame) return
    this.frame = requestAnimationFrame(() => {
      this.frame = 0
      const p = this.pending
      this.pending = null
      if (p && !this.destroyed) this.applyCrosshair(p)
    })
  }

  /** The hit-test id of the overlay under the pointer, from the 5.4 info or the older field. */
  private hoverOf(param: MouseEventParams): { id: string; x: number; y: number } | null {
    const id = param.hoveredInfo?.objectId ?? param.hoveredObjectId
    if (typeof id !== 'string' || param.point === undefined) return null
    return { id, x: param.point.x, y: param.point.y }
  }

  private setHovered(next: { id: string; x: number; y: number } | null) {
    const prev = this.hoveredNow
    if (prev?.id === next?.id && prev?.x === next?.x && prev?.y === next?.y) return
    this.hoveredNow = next
    this.store.setState({ hovered: next })
  }

  private applyCrosshair(param: MouseEventParams) {
    const byUser = this.pendingUser
    this.pendingUser = false
    // Before the early returns below: the pointer can move over an overlay without changing bar.
    this.setHovered(this.hoverOf(param))
    const data = this.feed.data()
    let time: number | null = null
    let price: number | null = null
    if (param.point !== undefined && param.logical !== undefined && data.length > 0) {
      const index = Math.min(data.length - 1, Math.max(0, Math.round(param.logical)))
      time = data[index]!.time
      if (param.paneIndex === PANE.price) price = this.candles.coordinateToPrice(param.point.y)
    } else if (param.time !== undefined && this.keyboardCursor) {
      // The keyboard's own crosshair: keep it.
      return
    }
    if (time === this.cursorTime && price === this.crosshairPrice) return
    this.cursorTime = time
    this.crosshairPrice = price
    this.keyboardCursor = false
    this.refreshSnapshots()
    if (byUser) this.emitUser(time, price)
    else if (param.point === undefined && this.userCursorShown) this.emitUser(null, null)
  }

  /**
   * Crosshair moves made by the user on this chart (pointer or keyboard), at most one per frame;
   * `null` when the pointer leaves or Escape clears it. Never fired for `followCursor`.
   */
  subscribeUserCursor(listener: UserCursorListener): () => void {
    this.userCursorListeners.add(listener)
    return () => this.userCursorListeners.delete(listener)
  }

  private emitUser(time: number | null, price: number | null) {
    this.userCursorShown = time !== null
    for (const listener of this.userCursorListeners) listener(time, price)
  }

  /**
   * Follows another chart's crosshair: the bar containing `time` (the last bar opening at or
   * before it), at `price` (or that bar's close). Clears when `time` is null, before the first
   * bar, or when the bar is outside the visible range (Lightweight Charts would clamp it to the
   * edge). Never scrolls and never notifies user listeners, so linked charts cannot loop.
   */
  followCursor(time: number | null, price: number | null) {
    if (this.destroyed) return
    if (time === null) return this.clearCursor()
    const index = this.indexAtOrBefore(time)
    const range = this.chart.timeScale().getVisibleLogicalRange()
    const bar = this.feed.data()[index]
    if (!bar || !range || index < Math.floor(range.from) || index > Math.ceil(range.to)) {
      return this.clearCursor()
    }
    this.keyboardCursor = true
    this.cursorTime = bar.time
    this.crosshairPrice = price
    this.chart.setCrosshairPosition(price ?? bar.close, bar.time, this.candles)
    this.refreshSnapshots()
  }

  /**
   * Moves the crosshair to the bar that contains `time` (the last bar opening at or before it),
   * so charts on other timeframes can follow one crosshair. The view scrolls to the bar only with
   * `scroll: true` (the keyboard); synchronised charts leave their view alone.
   */
  showCursorAt(time: number, { scroll = false }: { scroll?: boolean } = {}) {
    if (this.destroyed) return
    const index = this.indexAtOrBefore(time)
    const bar = this.feed.data()[index]
    if (!bar) return
    this.keyboardCursor = true
    this.cursorTime = bar.time
    this.crosshairPrice = null
    this.chart.setCrosshairPosition(bar.close, bar.time, this.candles)
    const range = scroll ? this.chart.timeScale().getVisibleLogicalRange() : null
    if (range) {
      const delta =
        index < range.from + 1
          ? index - range.from - 1
          : index > range.to - 1
            ? index - range.to + 1
            : 0
      if (delta !== 0) {
        this.chart
          .timeScale()
          .setVisibleLogicalRange({ from: range.from + delta, to: range.to + delta })
      }
    }
    this.refreshSnapshots()
  }

  clearCursor() {
    this.setHovered(null)
    this.cursorTime = null
    this.crosshairPrice = null
    this.keyboardCursor = false
    if (this.destroyed) return
    this.chart.clearCrosshairPosition()
    this.refreshSnapshots()
  }

  /**
   * The newest candle back at its resting place. The library's own `scrollToRealTime` does not
   * know the room the labels keep on the right, and would put candles under their names.
   */
  goToNewest(animated = true) {
    if (this.destroyed) return
    this.labels.goToNewest(animated)
  }

  // ---- keyboard ------------------------------------------------------------------------------

  act(action: ChartAction) {
    if (this.destroyed) return
    const data = this.feed.data()
    const time = this.chart.timeScale()
    if (action.type !== 'end') this.labels.stopGoing()
    switch (action.type) {
      case 'cursor': {
        if (data.length === 0) return
        // The cursor starts at the latest bar; after that each key moves it by one.
        const from = this.cursorTime === null ? -1 : this.indexOfTime(this.cursorTime)
        const next =
          from === -1 ? data.length - 1 : Math.min(data.length - 1, Math.max(0, from + action.step))
        const bar = data[next]
        if (!bar) return
        this.showCursorAt(bar.time, { scroll: true })
        this.emitUser(this.cursorTime, null)
        this.announce(next)
        return
      }
      case 'pan': {
        const range = time.getVisibleLogicalRange()
        const visible = range ? range.to - range.from : 50
        const step = Math.max(1, Math.round(visible * 0.1))
        time.scrollToPosition(time.scrollPosition() + action.dir * step, false)
        return
      }
      case 'zoom': {
        // A press before the next drawing starts from what the last one asked for: the chart
        // still shows the old bars then, and quick presses would be lost.
        const spacing = this.zoomAsked ?? this.drawnSpacing()
        const min = time.options().minBarSpacing
        const next = Math.min(
          MAX_BAR_SPACING,
          Math.max(min, action.dir === 1 ? spacing * 1.25 : spacing / 1.25),
        )
        this.zoomAsked = next
        cancelAnimationFrame(this.zoomFrame)
        this.zoomFrame = requestAnimationFrame(() => (this.zoomAsked = null))
        // Scrolled away, the right edge stays: with the labels' room in pixels the library
        // would move it as the bars grow.
        const position = this.labels.scrolledAway ? time.scrollPosition() : null
        time.applyOptions({ barSpacing: next })
        if (position !== null) time.scrollToPosition(position, false)
        return
      }
      case 'home': {
        if (data.length === 0) return
        const range = time.getVisibleLogicalRange()
        const visible = range ? range.to - range.from : 50
        time.setVisibleLogicalRange({ from: 0, to: visible })
        this.showCursorAt(data[0]!.time)
        this.emitUser(this.cursorTime, null)
        this.announce(0)
        return
      }
      case 'end':
        if (data.length === 0) return
        this.goToNewest()
        this.showCursorAt(data[data.length - 1]!.time)
        this.emitUser(this.cursorTime, null)
        this.announce(data.length - 1)
        return
      case 'escape':
        this.clearCursor()
        this.emitUser(null, null)
        return
    }
  }

  private announce(index: number) {
    const data = this.feed.data()
    const bar = data[index]
    if (!bar) return
    this.onAnnounce(
      describeBar(bar, data[index - 1]?.close ?? null, this.config.decimals, this.config.timeframe),
    )
  }

  // ---- older history -------------------------------------------------------------------------

  private readonly onRange = () => this.checkNearStart()

  private checkNearStart() {
    if (this.destroyed || !this.hasOlder) return
    const range = this.chart.timeScale().getVisibleLogicalRange()
    if (!range) return
    const info = this.candles.barsInLogicalRange(range)
    if (info && info.barsBefore < NEAR_START_BARS) this.onNearStart()
  }

  /** The x coordinate of a time, or null when it is off the scale. */
  timeToX(time: UTCTimestamp): number | null {
    const index = this.chart.timeScale().timeToIndex(time, true)
    return index === null
      ? null
      : this.chart.timeScale().logicalToCoordinate(index as unknown as Logical)
  }

  /**
   * The logical index of any time: exact for a loaded bar, interpolated between bars, and
   * extrapolated by one timeframe step per bar before the first or after the last. Unlike
   * `timeToX` it never snaps to a bar or clamps before the history. null without bars.
   */
  timeToLogical(time: number): Logical | null {
    const data = this.feed.data()
    if (data.length === 0) return null
    const step = TF_SECONDS[this.config.timeframe]
    // The marks ask for the same few hundred times in every frame of a pan, and the answer only
    // changes with the bars' times: it is kept until a bar comes or goes.
    const known = this.logicals
    const first = data[0]!.time
    const last = data[data.length - 1]!.time
    if (
      known.data !== data ||
      known.length !== data.length ||
      known.first !== first ||
      known.last !== last ||
      known.step !== step ||
      known.of.size >= LOGICALS_KEPT
    ) {
      Object.assign(known, { data, length: data.length, first, last, step })
      known.of.clear()
    }
    let logical = known.of.get(time)
    if (logical === undefined) known.of.set(time, (logical = this.logicalOf(data, step, time)))
    return logical
  }

  private readonly logicals = {
    data: null as unknown,
    length: 0,
    first: 0,
    last: 0,
    step: 0,
    of: new Map<number, Logical>(),
  }

  private logicalOf(data: readonly Bar[], step: number, time: number): Logical {
    const i = this.indexAtOrBefore(time)
    if (i === -1) return ((time - data[0]!.time) / step) as Logical
    const here = data[i]!.time
    const after = data[i + 1]
    if (!after) return (i + (time - here) / step) as Logical
    return (i + (time - here) / (after.time - here)) as Logical
  }

  /** The x of a logical index, also between two bars. */
  logicalToX(logical: number): number | null {
    return logicalToX(this.chart.timeScale(), logical)
  }

  /**
   * The most extreme non-spike high (or low) from the bar containing `time` to the last bar; the
   * earliest bar wins ties. null when there are no such bars.
   */
  extremeSince(time: number, side: 'high' | 'low'): { time: UTCTimestamp; price: number } | null {
    const data = this.feed.data()
    if (data.length === 0 || time > data[data.length - 1]!.time + TF_SECONDS[this.config.timeframe])
      return null
    let best: { time: UTCTimestamp; price: number } | null = null
    for (let i = Math.max(0, this.indexAtOrBefore(time)); i < data.length; i++) {
      const bar = data[i]!
      if (bar.spike) continue
      const price = side === 'high' ? bar.high : bar.low
      if (!best || (side === 'high' ? price > best.price : price < best.price))
        best = { time: bar.time, price }
    }
    return best
  }

  /** The newest bar's close, or null without bars. */
  get lastClose(): number | null {
    return this.feed.data().at(-1)?.close ?? null
  }

  get decimals(): number {
    return this.config.decimals
  }

  get timeframe(): Timeframe {
    return this.config.timeframe
  }

  get currentColors(): ChartColors {
    return this.colors
  }

  /** Last data, for tests and benchmarks. */
  get barCount(): number {
    return this.feed.data().length
  }

  /**
   * The bar spacing as drawn, to zoom from: the option does not follow wheel and pinch. The
   * visible range holds both of its end bars, so one bar more than their difference.
   */
  private drawnSpacing(): number {
    const time = this.chart.timeScale()
    const range = time.getVisibleLogicalRange()
    const width = time.width()
    if (!range || width <= 0) return time.options().barSpacing
    return width / Math.max(1, range.to - range.from + 1)
  }

  destroy() {
    if (this.destroyed) return
    this.destroyed = true
    if (this.frame) cancelAnimationFrame(this.frame)
    cancelAnimationFrame(this.zoomFrame)
    this.cancelPending()
    this.labels.dispose()
    this.chart.unsubscribeCrosshairMove(this.onCrosshair)
    this.chart.timeScale().unsubscribeVisibleLogicalRangeChange(this.onRange)
    this.chart.remove()
  }
}
