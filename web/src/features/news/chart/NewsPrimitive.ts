import type {
  ISeriesPrimitive,
  Logical,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import { TF_SECONDS } from '@/features/chart/candles'
import type { ChartController } from '@/features/chart/controller'
import { ViewKey } from '@/features/gaps/chart/viewKey'
import { barsPerCell, groupMarks, type MarkGroup } from '@/features/news/chart/newsMarks'
import type { MarksTimeframe, NewsMark } from '@/lib/news'

/**
 * Which news marks share one mark in the current view. It draws nothing: the marks are labels
 * (`spots.ts`), and `onGroups` hears when the grouping changed.
 */
export class NewsPrimitive implements ISeriesPrimitive {
  private marks: readonly NewsMark[] = []
  private groups: MarkGroup[] = []
  /** The groups' ids and sizes, to tell a regrouping from a scroll. */
  private told = ''
  private paneWidth = 0
  private onGroups: (groups: readonly MarkGroup[]) => void = () => {}
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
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

  /** Newest first. */
  setMarks(marks: readonly NewsMark[]): void {
    this.marks = marks
    this.bars.clear()
    this.viewKey.reset()
    this.param?.requestUpdate()
  }

  /** Told of each new grouping until the returned function is called. */
  listen(onGroups: (groups: readonly MarkGroup[]) => void): () => void {
    this.onGroups = onGroups
    this.told = ''
    this.viewKey.reset()
    return () => {
      this.onGroups = () => {}
    }
  }

  attached(param: SeriesAttachedParameter<Time, SeriesType>): void {
    this.param = param
    this.viewKey.reset()
  }

  detached(): void {
    this.param = null
    this.viewKey.reset()
    this.bars.clear()
    this.groups = []
    this.told = ''
  }

  /** The groups in view, left to right. */
  inView(): MarkGroup[] {
    this.updateAllViews()
    return this.groups
      .filter((g) => {
        const x = this.barX(g.bar)
        return x !== null && x >= 0 && x <= this.paneWidth
      })
      .reverse()
  }

  /** The marks of the group with this label id. */
  marksAt(id: string): NewsMark[] | null {
    return this.groups.find((g) => groupId(g) === id)?.marks ?? null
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
    this.groups = []
    if (!range || !last) return this.tell()
    const barsOf = `${key[3]} ${key[4]}`
    if (barsOf !== this.barsOf) {
      this.bars.clear()
      this.barsOf = barsOf
    }
    // Only now: the options are a copy, and this runs many times a frame.
    const { barSpacing } = time.options()
    const cell = barsPerCell(barSpacing) * this.step
    this.groups = groupMarks(this.marks, cell, barSpacing, (t) => this.barAt(t))
    this.tell()
  }

  private tell(): void {
    const told = this.groups.map((g) => `${groupId(g)}×${g.marks.length}@${g.bar}`).join()
    if (told === this.told) return
    this.told = told
    this.onGroups(this.groups)
  }

  paneViews() {
    return []
  }
}

export const groupId = (group: MarkGroup) => `news:${group.marks[0]!.id}`
