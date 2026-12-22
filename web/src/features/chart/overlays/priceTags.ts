import type {
  ISeriesPrimitive,
  ISeriesPrimitiveAxisView,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import type { ChartColors } from '@/features/chart/colors'
import type { PriceTag } from '@/features/chart/overlays/types'

/** Height of one price-scale label, with a little air. */
const LABEL_HEIGHT = 20

/** How many tags fit in a pane of this height, leaving room for the current-price label. */
export function maxTagCount(paneHeight: number): number {
  return Math.max(0, Math.floor(paneHeight / LABEL_HEIGHT) - 1)
}

/**
 * De-clutters tags: tags whose formatted price is equal merge into one ("T1 · Gap 96,150"), the
 * rest are ordered by priority and then by distance to the current price, and only `maxCount`
 * are kept. The overlap of the remaining labels is handled by Lightweight Charts' `alignLabels`.
 */
export function selectTags(
  tags: readonly PriceTag[],
  maxCount: number,
  current: number | null,
  format: (price: number) => string,
): PriceTag[] {
  if (maxCount <= 0 || tags.length === 0) return []
  const groups = new Map<string, PriceTag[]>()
  for (const tag of tags) {
    const key = format(tag.price)
    const group = groups.get(key)
    if (group) group.push(tag)
    else groups.set(key, [tag])
  }
  const merged: PriceTag[] = []
  for (const group of groups.values()) {
    const sorted = [...group].sort((a, b) => b.priority - a.priority)
    const top = sorted[0]!
    const labels = sorted.map((t) => t.label).filter((l): l is string => !!l)
    merged.push(
      sorted.length === 1
        ? top
        : { ...top, id: sorted.map((t) => t.id).join('+'), label: labels.join(' · ') || undefined },
    )
  }
  const distance = (t: PriceTag) => (current === null ? 0 : Math.abs(t.price - current))
  merged.sort((a, b) => b.priority - a.priority || distance(a) - distance(b))
  return merged.slice(0, maxCount)
}

/**
 * A series primitive that owns every overlay's price-scale tags and draws only the selected ones.
 * Overlays call `set(owner, tags)`; the current price keeps the candle series' own label.
 */
export class PriceTagLayer implements ISeriesPrimitive {
  private owners = new Map<string, readonly PriceTag[]>()
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private views: readonly ISeriesPrimitiveAxisView[] = []
  private viewKey = ''
  private dirty = true
  private texts = ''

  private readonly getColors: () => ChartColors
  private readonly getFormat: () => (price: number) => string
  private readonly getCurrent: () => number | null

  constructor(
    getColors: () => ChartColors,
    getFormat: () => (price: number) => string,
    getCurrent: () => number | null,
  ) {
    this.getColors = getColors
    this.getFormat = getFormat
    this.getCurrent = getCurrent
  }

  set(owner: string, tags: readonly PriceTag[]) {
    this.owners.set(owner, tags)
    this.invalidate()
  }

  clear(owner: string) {
    if (this.owners.delete(owner)) this.invalidate()
  }

  /** Call when colours or the price format change. */
  invalidate() {
    this.dirty = true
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
    const height = param.chart.paneSize(0).height
    const current = this.getCurrent()
    const key = `${maxTagCount(height)}|${current}`
    if (!this.dirty && key === this.viewKey) return
    this.dirty = false
    this.viewKey = key
    const all = [...this.owners.values()].flat()
    const selected = selectTags(all, maxTagCount(height), current, this.getFormat())
    const format = this.getFormat()
    const colors = this.getColors()
    const text = (tag: PriceTag) =>
      tag.label ? `${tag.label} ${format(tag.price)}` : format(tag.price)
    this.relayout(selected.map(text).join('|'))
    this.views = selected.map((tag) => ({
      coordinate: () => param.series.priceToCoordinate(tag.price) ?? -1,
      text: () => text(tag),
      backColor: () => colors.tone(tag.tone),
      textColor: () => colors.background,
      visible: () => param.series.priceToCoordinate(tag.price) !== null,
      tickVisible: () => true,
    }))
  }

  /**
   * Lightweight Charts measures the price scale's width on a full update only, and a primitive's
   * `requestUpdate` is not one: tags set after the last data change (a replay chart) would be cut
   * off. So when the tags' texts change, and only then (never on an ordinary tick), ask for a full
   * update, after this paint.
   */
  private relayout(texts: string) {
    if (texts === this.texts) return
    this.texts = texts
    queueMicrotask(() => this.param?.chart.applyOptions({}))
  }

  priceAxisViews() {
    return this.views
  }
}
