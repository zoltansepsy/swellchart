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
import { barsPerCell, groupMarks, MIN_SPACING } from '@/features/news/chart/newsMarks'
import {
  groupId,
  MOVE_SPACING,
  type MoveGroup,
  type MoveMark,
} from '@/features/news/moves/chart/marks'
import type { Timeframe } from '@/lib/contract'

/**
 * Which moves share one mark in the current view, as `NewsPrimitive` does for the news. It draws
 * nothing: the marks are labels. A move whose candle is not loaded, or whose market was closed
 * then, has no mark: any other candle would show it at a time it was not.
 */
export class MovesPrimitive implements ISeriesPrimitive {
  private marks: readonly MoveMark[] = []
  private groups: MoveGroup[] = []
  private told = ''
  private paneWidth = 0
  private onGroups: (groups: readonly MoveGroup[]) => void = () => {}
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private readonly viewKey = new ViewKey()

  private readonly controller: Pick<ChartController, 'timeToLogical' | 'logicalToX'>
  private readonly step: number

  constructor(
    controller: Pick<ChartController, 'timeToLogical' | 'logicalToX'>,
    timeframe: Timeframe,
  ) {
    this.controller = controller
    this.step = TF_SECONDS[timeframe]
  }

  /** Newest first. */
  setMarks(marks: readonly MoveMark[]): void {
    this.marks = marks
    this.viewKey.reset()
    this.param?.requestUpdate()
  }

  /** Told of each new grouping until the returned function is called. */
  listen(onGroups: (groups: readonly MoveGroup[]) => void): () => void {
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
    this.groups = []
    this.told = ''
  }

  /** The groups in view, left to right. */
  inView(): MoveGroup[] {
    this.updateAllViews()
    return this.groups
      .filter((g) => {
        const x = this.controller.logicalToX(g.bar as Logical)
        return x !== null && x >= 0 && x <= this.paneWidth
      })
      .reverse()
  }

  groupOf(id: string): MoveGroup | null {
    return this.groups.find((g) => groupId(g) === id) ?? null
  }

  /** The index of the candle that holds a time, or null. */
  barAt(seconds: number): number | null {
    const logical = this.controller.timeToLogical(seconds)
    if (logical === null) return null
    const index = Math.floor(logical + 1e-6)
    const bar = this.param?.series.dataByIndex(index)
    if (!bar || seconds < Number(bar.time) || seconds >= Number(bar.time) + this.step) return null
    return index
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
    if (range && last) {
      const { barSpacing } = time.options()
      // Cells for marks this much wider than the news'.
      const cell = barsPerCell((barSpacing * MIN_SPACING) / MOVE_SPACING) * this.step
      this.groups = groupMarks(this.marks, cell, barSpacing, (t) => this.barAt(t), MOVE_SPACING)
    }
    const told = this.groups.map((g) => `${groupId(g)}×${g.marks.length}@${g.bar}`).join()
    if (told === this.told) return
    this.told = told
    this.onGroups(this.groups)
  }

  paneViews() {
    return []
  }
}
