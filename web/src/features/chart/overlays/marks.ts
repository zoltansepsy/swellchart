/*
 * What a layer says about the marks it draws, for the card under the pointer (`ChartHint`) and the
 * list "What is on the chart now" (`ChartList`). A mark is known by its hit id: the one its label
 * or its own hit test gives.
 */
import { useEffect } from 'react'

import { useChart } from '@/features/chart/overlays/hooks'
import type { TouchHit } from '@/features/chart/clickTarget'
import type { TermKey } from '@/features/help/terms'

/** In the order the list shows them. */
export const MARK_GROUPS = ['Yours', 'Plan', 'Wave count', 'Gaps', 'Other'] as const
export type MarkGroupName = (typeof MARK_GROUPS)[number]

export interface MarkCard {
  name: string
  /** Whose explanation the card shows. */
  term?: TermKey
  /** Shown first and in every form of the card: what is wrong or may be, one to a line. */
  warnings?: readonly string[]
  /** The value now and the other facts, one to a line. */
  lines: readonly string[]
}

export interface ListedMark {
  id: string
  /** Where it is, for the order of the list and the distance; null: not at a price. */
  price: number | null
  /** The price is converted or estimated: "≈" before it, as on the chart. */
  approximate?: boolean
}

export interface MarkSource {
  group: MarkGroupName
  /** Null: the id is not one of this layer's marks. */
  card: (id: string) => MarkCard | null
  /** The marks on the chart now. */
  list: () => readonly ListedMark[]
  /** The layer shows a card of its own (news): `select` opens it, and there is no hint card. */
  ownCard?: boolean
  /** A click or tap on it opens its details, so no card is pinned over them. */
  opens?: (id: string) => boolean
  /** What choosing it does besides showing its card, such as selecting a wave count. */
  select?: (id: string) => void
  /** A finger's hit on a mark that has neither a label nor a click target of its own. */
  hit?: (x: number, y: number, reach: number) => TouchHit | null
}

/** Says what a layer's marks are while mounted. Memoise the source; owners must not share a name. */
export function useMarks(owner: string, source: MarkSource | null) {
  const { marks } = useChart()
  useEffect(() => {
    if (!source) return
    marks.set(owner, source)
    return () => marks.delete(owner)
  }, [marks, owner, source])
}

/** The card of a hit id, and the source that gave it. */
export function findMark(
  sources: ReadonlyMap<string, MarkSource>,
  id: string,
): { card: MarkCard; source: MarkSource } | null {
  for (const source of sources.values()) {
    const card = source.card(id)
    if (card) return { card, source }
  }
  return null
}
