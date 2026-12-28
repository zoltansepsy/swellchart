/*
 * What a layer asks the label layout for. A layer only names what it wants to show; `layout.ts`
 * places all of it so that no two texts touch, and `LabelLayer` draws it (README, "Labels").
 */

import type { Tone } from '@/features/chart/overlays/types'

export type LevelKind = 'own' | 'plan' | 'count' | 'price' | 'roadmap' | 'gap'
export type LevelLine = 'solid' | 'dashed' | 'dotted'

/** A price with a name: goes into the column at the right. */
export interface LevelLabel {
  /** Also the hit id for hover and tap. */
  id: string
  kind: LevelKind
  price: number
  /** "Your entry, long 0.12 BTC" */
  text: string
  /** "Your entry": panes below 480 px, and when `text` does not fit. */
  short: string
  /**
   * "Entry · no stop": the shortest name, its warning whole. Taken when `short` does not fit the
   * column; it may be wider than the column's share, and is cut only if the pane cannot hold it.
   */
  least?: string
  /** "no stop": the warning inside `text`, `short` and `least`, so that a merged label keeps it. */
  warn?: string
  tone: Tone
  /**
   * Lower is more important: one's own levels 1 to 3.5, price now 4, the invalid level 5, the
   * plan's stop 6, entry 7 and liquidation 8, targets 9 and on.
   */
  rank: number
  /** May not be dropped while the pane has room for the labels that may not. */
  keep?: boolean
  /** One's own entry, stop or liquidation: stays on a small pane too, where `keep` alone does not. */
  stays?: boolean
  /**
   * Whose level it is, such as a position's id. Levels of different groups are never merged or
   * folded into one label. With two positions, `text` and `short` should name the side.
   */
  group?: string
  /**
   * Levels of one group and name that are close may become one "…, 2 orders". Only for take
   * profits: never for an entry, a stop or a liquidation (ranks 1 to 3 are not folded anyway).
   */
  fold?: boolean
  /** A line at the price, drawn by the label layer and ended before any name. None: no line. */
  line?: LevelLine
  lineWidth?: number
  /** The time (s) the line starts at; the left edge without it. */
  from?: number
}

export interface Point {
  x: number
  y: number
}

export interface Box {
  x: number
  y: number
  w: number
  h: number
}

/** A plain text on a plate, outlined, a wave pill (filled or hollow), or faded. */
export type SpotLook = 'plate' | 'outline' | 'pill' | 'hollow' | 'faded'

/** A text at a point: a wave number, a gap's name, a release, news. */
export interface SpotLabel {
  /**
   * A name that has to be read, such as a main wave of the count being shown: placed before all
   * other spots, on candles if nothing else is free, and in place of the column's labels other
   * than one's own levels and the price.
   */
  must?: boolean
  /** It may stand in the strip kept free at the newest candle: it names a point there. */
  atNewest?: boolean
  id: string
  text: string
  short?: string
  tone: Tone
  look?: SpotLook
  rank: number
  /**
   * Top left corners for a label of this size, in pane pixels, tried in this order. Called again
   * when the view changed, so it has to read the chart's coordinates each time.
   */
  places: (w: number, h: number) => readonly Point[]
  /**
   * The point a thin line goes to when the label is not at its first place; given the label's box,
   * for a label that needs none while it stands near.
   */
  leader?: (box: Box) => Point | null
  /**
   * Refuses a place that the layout would take, for what only the label knows. Asked last, so it
   * may cost more than `places`.
   */
  fits?: (box: Box) => boolean
  /** Counted and not placed where the pane already folds level labels, as a small phone's does. */
  afterLevels?: boolean
  /**
   * `short` is a mark rather than a name, such as a release's dot: it may lie over candles, so
   * that its card can still be reached.
   */
  shortOver?: boolean
  /** Same key at the same spot: one label. */
  mergeKey?: string
  /** The text of a merged label; the best ranked comes first. */
  merge?: (labels: readonly SpotLabel[]) => { text: string; short?: string }
}
