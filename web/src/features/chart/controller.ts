import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type MouseEventParams,
  type Logical,
  type Time,
  type TickMarkType,
  type UTCTimestamp,
} from 'lightweight-charts'
import type { StoreApi } from 'zustand/vanilla'

import { currentBarSpacing } from '@/features/chart/barSpacing'
import { NEAR_START_BARS, type Bar } from '@/features/chart/candles'
import type { ChartState, Snapshot } from '@/features/chart/chartStore'
import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import { createCandleFeed, type FeedChange } from '@/features/chart/feed'
import { macd as macdOf, rsi as rsiOf, type MacdResult } from '@/features/chart/indicators'
import type { ChartAction } from '@/features/chart/keyboard'
import { PaneTitlePrimitive } from '@/features/chart/overlays/PaneTitlePrimitive'
import { PriceTagLayer } from '@/features/chart/overlays/priceTags'
import { createRegistry, type Registry } from '@/features/chart/overlays/registry'
import type { ReadoutProvider, ReadoutSlot } from '@/features/chart/overlays/types'
import { describeBar } from '@/features/chart/readout'
import type { SummaryStats } from '@/features/chart/summary'
import { formatBarTime, formatTick, usesUtcDates } from '@/features/chart/timeFormat'
import type { Timeframe } from '@/lib/contract'
import { priceFormatter } from '@/lib/format'
import type { ChartPane } from '@/stores/ui'

export interface InstrumentConfig {
  decimals: number
  tickSize: number
  timeframe: Timeframe
}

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

const PANE = { price: 0, volume: 1, rsi: 2, macd: 3 } as const
const MAX_BAR_SPACING = 50
const SUMMARY_BARS = 50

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
  readonly readoutSlots: Registry<ReadoutSlot, ReadoutProvider> = createRegistry()
  readonly summaryLines: Registry<string, string> = createRegistry()
  readonly tags: PriceTagLayer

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
  private rsiValues: Float64Array | null = null
  private macdValues: MacdResult | null = null
  private cursorTime: number | null = null
  private crosshairPrice: number | null = null
  private pending: MouseEventParams | null = null
  private frame = 0
  private destroyed = false
  private keyboardCursor = false
  private hasOlder = true
  private hasData = false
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
      rightPriceScale: { borderColor: c.border },
      timeScale: {
        borderColor: c.border,
        rightOffset: 4,
        barSpacing: 7,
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
      [PANE.volume, 'Volume'],
      [PANE.rsi, 'RSI 14'],
      [PANE.macd, 'MACD 12 26 9'],
    ] as const) {
      const pane = panes[index]
      if (!pane) continue
      pane.setStretchFactor(1)
      const title = new PaneTitlePrimitive(text, c.text)
      this.titles.push(title)
      pane.attachPrimitive(title)
    }
    this.applyPaneVisibility()

    this.tags = new PriceTagLayer(
      () => this.colors,
      () => {
        const format = priceFormatter(this.config.decimals)
        return (price) => format.format(price)
      },
      () => this.feed.data().at(-1)?.close ?? null,
    )
    this.candles.attachPrimitive(this.tags)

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
    if (config.decimals !== old.decimals || config.tickSize !== old.tickSize) {
      this.candles.applyOptions({ priceFormat: this.priceFormat() })
      for (const s of [this.macdHist, this.macdLine, this.signalLine]) {
        s.applyOptions({ priceFormat: this.macdFormat() })
      }
      this.tags.invalidate()
    }
    if (config.timeframe !== old.timeframe) {
      this.chart.applyOptions({
        timeScale: { timeVisible: !usesUtcDates(config.timeframe) },
      })
    }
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
    this.tags.invalidate()
    // Per-item colours depend on the theme.
    if (this.hasData) {
      this.setCandleData()
      this.setVolumeData()
      if (this.panes.macd) this.setMacdData()
    }
  }

  /** Re-measures the canvas text once the real font has loaded. */
  reapplyFont() {
    if (!this.destroyed) this.chart.applyOptions({ layout: { fontFamily: CHART_FONT } })
  }

  // ---- panes ---------------------------------------------------------------------------------

  setPanes(panes: Record<ChartPane, boolean>) {
    const before = this.panes
    this.panes = panes
    this.applyPaneVisibility()
    if (!this.hasData) return
    if (panes.volume && !before.volume) this.setVolumeData()
    if (panes.rsi && !before.rsi) {
      this.computeIndicators()
      this.setRsiData()
    }
    if (panes.macd && !before.macd) {
      this.computeIndicators()
      this.setMacdData()
    }
    if (!panes.volume) this.volume.setData([])
    if (!panes.rsi) this.rsiLine.setData([])
    if (!panes.macd) for (const s of [this.macdHist, this.macdLine, this.signalLine]) s.setData([])
    if (!panes.rsi) this.rsiValues = null
    if (!panes.macd) this.macdValues = null
    this.refreshSnapshots()
  }

  private applyPaneVisibility() {
    const panes = this.chart.panes()
    panes[PANE.volume]?.setVisible(this.panes.volume)
    panes[PANE.rsi]?.setVisible(this.panes.rsi)
    panes[PANE.macd]?.setVisible(this.panes.macd)
  }

  // ---- data ----------------------------------------------------------------------------------

  /** Pushes the merged data; only what changed reaches the series. */
  setData(key: string, history: readonly Bar[], tail: readonly Bar[]) {
    if (this.destroyed) return
    const change = this.feed.sync(key, history, tail)
    if (change.kind === 'none') return
    if (change.kind === 'full') this.applyFull(change)
    else this.applyPatch(change)
    this.hasData = this.feed.data().length > 0
    this.refreshSnapshots()
  }

  private applyFull(change: Extract<FeedChange, { kind: 'full' }>) {
    if (change.keyChanged) this.cursorTime = null
    this.setCandleData()
    if (this.panes.volume) this.setVolumeData()
    if (this.panes.rsi || this.panes.macd) this.computeIndicators()
    if (this.panes.rsi) this.setRsiData()
    if (this.panes.macd) this.setMacdData()
    if (change.keyChanged) {
      this.chart.timeScale().resetTimeScale()
      this.candles.priceScale().setAutoScale(true)
    }
    this.checkNearStart()
  }

  private applyPatch(change: Extract<FeedChange, { kind: 'patch' }>) {
    const data = this.feed.data()
    const { changed, appendedFrom, oldLength } = change
    const push = (index: number) => {
      const bar = data[index]
      if (!bar) return
      const historical = index < oldLength - 1
      this.candles.update(candleItem(bar, this.colors), historical)
      if (this.panes.volume) this.volume.update(volumeItem(bar, this.colors), historical)
    }
    for (const i of changed) push(i)
    if (appendedFrom !== null) for (let i = appendedFrom; i < data.length; i++) push(i)

    if (this.panes.rsi || this.panes.macd) {
      this.computeIndicators()
      const from = Math.min(changed[0] ?? Infinity, appendedFrom ?? Infinity)
      if (from >= data.length - 2) {
        for (let i = from; i < data.length; i++) this.updateIndicatorsAt(i, i < oldLength - 1)
      } else {
        if (this.panes.rsi) this.setRsiData()
        if (this.panes.macd) this.setMacdData()
      }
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

  private computeIndicators() {
    const closes = this.feed.data().map((b) => b.close)
    if (this.panes.rsi) this.rsiValues = rsiOf(closes)
    if (this.panes.macd) this.macdValues = macdOf(closes)
  }

  private setRsiData() {
    const data = this.feed.data()
    const values = this.rsiValues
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
    const m = this.macdValues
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

  private updateIndicatorsAt(index: number, historical: boolean) {
    const time = this.feed.data()[index]?.time
    if (time === undefined) return
    const r = this.rsiValues
    if (this.panes.rsi && r && !Number.isNaN(r[index]!)) {
      this.rsiLine.update({ time, value: r[index]! }, historical)
    }
    const m = this.macdValues
    if (this.panes.macd && m) {
      if (!Number.isNaN(m.macd[index]!))
        this.macdLine.update({ time, value: m.macd[index]! }, historical)
      if (!Number.isNaN(m.signal[index]!)) {
        this.signalLine.update({ time, value: m.signal[index]! }, historical)
      }
      const h = m.hist[index]!
      if (!Number.isNaN(h)) {
        this.macdHist.update(
          { time, value: h, color: h >= 0 ? this.colors.bullFill : this.colors.bearFill },
          historical,
        )
      }
    }
  }

  // ---- snapshots and crosshair ---------------------------------------------------------------

  private snapshotAt(index: number): Snapshot | null {
    const data = this.feed.data()
    const bar = data[index]
    if (!bar) return null
    const m = this.macdValues
    const r = this.rsiValues?.[index]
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
      latest: this.snapshotAt(data.length - 1),
      crosshair: crosshairIndex >= 0 ? this.snapshotAt(crosshairIndex) : null,
      crosshairPrice: crosshairIndex >= 0 ? this.crosshairPrice : null,
      stats: this.stats(),
    })
  }

  private readonly onCrosshair = (param: MouseEventParams) => {
    this.pending = param
    if (this.frame) return
    this.frame = requestAnimationFrame(() => {
      this.frame = 0
      const p = this.pending
      this.pending = null
      if (p && !this.destroyed) this.applyCrosshair(p)
    })
  }

  private applyCrosshair(param: MouseEventParams) {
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
  }

  /** Moves the crosshair to a bar, scrolling it into view (keyboard, and synced charts). */
  showCursorAt(time: number) {
    const index = this.indexOfTime(time)
    const bar = this.feed.data()[index]
    if (!bar || this.destroyed) return
    this.keyboardCursor = true
    this.cursorTime = bar.time
    this.crosshairPrice = null
    this.chart.setCrosshairPosition(bar.close, bar.time, this.candles)
    const range = this.chart.timeScale().getVisibleLogicalRange()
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
    this.cursorTime = null
    this.crosshairPrice = null
    this.keyboardCursor = false
    if (this.destroyed) return
    this.chart.clearCrosshairPosition()
    this.refreshSnapshots()
  }

  // ---- keyboard ------------------------------------------------------------------------------

  act(action: ChartAction) {
    if (this.destroyed) return
    const data = this.feed.data()
    const time = this.chart.timeScale()
    switch (action.type) {
      case 'cursor': {
        if (data.length === 0) return
        // The cursor starts at the latest bar; after that each key moves it by one.
        const from = this.cursorTime === null ? -1 : this.indexOfTime(this.cursorTime)
        const next =
          from === -1 ? data.length - 1 : Math.min(data.length - 1, Math.max(0, from + action.step))
        const bar = data[next]
        if (!bar) return
        this.showCursorAt(bar.time)
        this.onAnnounce(
          describeBar(
            bar,
            data[next - 1]?.close ?? null,
            this.config.decimals,
            this.config.timeframe,
          ),
        )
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
        const spacing = currentBarSpacing(this.chart)
        const min = time.options().minBarSpacing
        const next = action.dir === 1 ? spacing * 1.25 : spacing / 1.25
        time.applyOptions({ barSpacing: Math.min(MAX_BAR_SPACING, Math.max(min, next)) })
        return
      }
      case 'home': {
        const range = time.getVisibleLogicalRange()
        const visible = range ? range.to - range.from : 50
        time.setVisibleLogicalRange({ from: 0, to: visible })
        return
      }
      case 'end':
        time.scrollToRealTime()
        return
      case 'escape':
        this.clearCursor()
        return
    }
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

  destroy() {
    if (this.destroyed) return
    this.destroyed = true
    if (this.frame) cancelAnimationFrame(this.frame)
    this.chart.unsubscribeCrosshairMove(this.onCrosshair)
    this.chart.timeScale().unsubscribeVisibleLogicalRangeChange(this.onRange)
    this.chart.remove()
  }
}
