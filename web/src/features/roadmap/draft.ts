/** The road map form: what is typed, what is wrong with it and what is sent. Pure. */
import { parsePrice, priceProblem } from '@/features/plans/format'
import { priceText } from '@/features/roadmap/text'
import type { Direction } from '@/lib/contract'
import type { RoadMap, StageIn } from '@/lib/roadMaps'

export const NAME_MAX = 80
export const NOTE_MAX = 500

export interface StageDraft {
  /** Tells the fieldsets apart while stages are added and removed. */
  key: string
  /** The stage's number as stored; null for a new one. */
  was: number | null
  low: string
  high: string
  from: string
  to: string
  note: string
  cancelBelow: string
  cancelAbove: string
}

export interface FormDraft {
  name: string
  instrument: string
  /** As a percent. */
  reversal: string
  /** Of stage 1; the others alternate. */
  first: Direction
  stages: StageDraft[]
  /** The edited map's reversal: sent as it is unless the field is changed. */
  storedReversal?: number
}

let keys = 0

export const emptyStage = (): StageDraft => ({
  key: `new-${++keys}`,
  was: null,
  low: '',
  high: '',
  from: '',
  to: '',
  note: '',
  cancelBelow: '',
  cancelAbove: '',
})

export function emptyDraft(instrument: string, reversal: number): FormDraft {
  return {
    name: '',
    instrument,
    reversal: String(percent(reversal)),
    first: 'down',
    stages: [emptyStage()],
  }
}

const percent = (fraction: number) => Math.round(fraction * 1000) / 10

export function draftOf(map: RoadMap): FormDraft {
  const typed = (price: number | null) => (price === null ? '' : String(price))
  return {
    name: map.name,
    instrument: map.instrument,
    reversal: String(percent(map.reversal)),
    storedReversal: map.reversal,
    first: map.stages[0]?.direction ?? 'down',
    stages: map.stages.map((s) => ({
      key: `stored-${s.number}`,
      was: s.number,
      low: typed(s.low),
      high: typed(s.high),
      from: s.window_from ?? '',
      to: s.window_to ?? '',
      note: s.note ?? '',
      cancelBelow: typed(s.cancel_below),
      cancelAbove: typed(s.cancel_above),
    })),
  }
}

export function directionOf(draft: FormDraft, i: number): Direction {
  const other = draft.first === 'up' ? 'down' : 'up'
  return i % 2 === 0 ? draft.first : other
}

export function stagesOf(draft: FormDraft): StageIn[] {
  return draft.stages.map((s, i) => ({
    direction: directionOf(draft, i),
    low: parsePrice(s.low),
    high: parsePrice(s.high),
    window_from: s.from || null,
    window_to: s.to || null,
    note: s.note.trim() || null,
    cancel_below: parsePrice(s.cancelBelow),
    cancel_above: parsePrice(s.cancelAbove),
    was: s.was,
  }))
}

/** The zone typed for a stage, or null while there is none that can be measured. */
export function typedZone(stage: StageDraft): { low: number | null; high: number | null } | null {
  const low = parsePrice(stage.low)
  const high = parsePrice(stage.high)
  if (low === null && high === null) return null
  if ([low, high].some((price) => price !== null && priceProblem(price))) return null
  return low !== null && high !== null && low >= high ? null : { low, high }
}

export function reversalOf({ reversal, storedReversal }: FormDraft): number {
  // The field shows one decimal: what it does not show must not be lost.
  if (storedReversal !== undefined && reversal === String(percent(storedReversal))) {
    return storedReversal
  }
  return Number(reversal.replace(',', '.')) / 100
}

export const isChanged = ({ draft, base }: { draft: FormDraft; base: FormDraft }) =>
  JSON.stringify(draft) !== JSON.stringify(base)

/** The draft's stages numbered as `saved` stored them, so that their progress follows them. */
export function renumbered(draft: FormDraft, saved: readonly StageDraft[]): FormDraft {
  const numbers = new Map(saved.map((s, i) => [s.key, i + 1]))
  return { ...draft, stages: draft.stages.map((s) => ({ ...s, was: numbers.get(s.key) ?? null })) }
}

/** The level that cancels stage `i` when none is typed: the previous zone's far edge. */
export function defaultCancel(draft: FormDraft, i: number): string | null {
  if (i === 0) return null
  const previous = draft.stages[i - 1]!
  const up = directionOf(draft, i) === 'up'
  const price = parsePrice(up ? previous.low : previous.high)
  if (price === null || priceProblem(price)) return null
  return `${priceText(price)} (stage ${i}'s ${up ? 'low' : 'high'})`
}

/** The field a problem sits under: `name`, `reversal` or `<stage key>.<field>`. */
export type Problems = Record<string, string>

const PRICE_FIELDS = ['low', 'high', 'cancelBelow', 'cancelAbove'] as const

/** The same rules as the API's (`roadmap.rules.problem`), one message per field. */
export function draftProblems(draft: FormDraft): Problems {
  const problems: Problems = {}
  const add = (field: string, message: string) => (problems[field] ??= message)
  if (!draft.name.trim()) add('name', 'Give the road map a name')
  const reversal = reversalOf(draft)
  if (!(reversal >= 0.01 && reversal <= 0.5)) add('reversal', 'Enter a percentage from 1 to 50')

  const stages = stagesOf(draft)
  stages.forEach((stage, i) => {
    const at = (field: keyof StageDraft) => `${draft.stages[i]!.key}.${field}`
    for (const field of PRICE_FIELDS) {
      const price = parsePrice(draft.stages[i]![field])
      const found = price === null ? null : priceProblem(price)
      if (found) add(at(field), found)
    }
    const up = stage.direction === 'up'
    const { low, high, window_from: from, window_to: to } = stage
    if (up && low === null) add(at('low'), 'A stage up needs its lower price')
    if (!up && high === null) add(at('high'), 'A stage down needs its upper price')
    if (low !== null && high !== null && low >= high) {
      add(at('high'), 'Must be above the lower price')
    }
    const previous = stages[i - 1]
    if (previous) {
      if (up && low !== null && previous.high !== null && low < previous.high) {
        add(at('low'), `Must not start below stage ${i}'s zone`)
      }
      if (!up && high !== null && previous.low !== null && high > previous.low) {
        add(at('high'), `Must not reach above stage ${i}'s zone`)
      }
    }
    if (from && to && from > to) add(at('to'), 'Is before the earliest date')
    if (previous?.window_from && from && from < previous.window_from) {
      add(at('from'), `Is before stage ${i} starts`)
    }
    if (stage.cancel_below !== null && (low === null || stage.cancel_below >= low)) {
      add(at('cancelBelow'), 'Must be under the zone')
    }
    if (stage.cancel_above !== null && (high === null || stage.cancel_above <= high)) {
      add(at('cancelAbove'), 'Must be over the zone')
    }
  })
  return problems
}
