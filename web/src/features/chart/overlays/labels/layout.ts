/*
 * The one layout of all chart labels: pure functions, no DOM and no chart. Text widths come in
 * through `Measure`, prices become pane pixels through `toY`. Two boxes it places are never closer
 * than `GAP`, and it is deterministic: labels of equal rank are ordered by their id, never by the
 * order in which layers asked.
 */

import type { Box, LevelLabel, Point, SpotLabel } from './types'

/** The width of a text in the chart's label font. Should cache. */
export type Measure = (text: string) => number

/** The least space between two boxes. */
export const GAP = 3
export const LEVEL_HEIGHT = 20
/** The height of the column's labels when even the ones to keep do not fit. */
export const TIGHT_HEIGHT = 16
export const SPOT_HEIGHT = 18
/** Panes below this width use the short texts. */
export const COMPACT_WIDTH = 480
/** Space between the column and the price axis. */
export const EDGE = 4
/** Free left of the widest column label, for the leader lines. */
const LEADER = 12
/** A label this far from its line's height gets a leader line. */
const OFF_HEIGHT = 4
/** Count and plan levels outside the pane stay within this share of the current price. */
const NEAR = 0.35
/** How far past a threshold a level must go before it changes back, so that ticks move nothing. */
const SLACK = 4
/** The same for the share of `NEAR`. */
const NEAR_SLACK = 0.01
/** The column is never wider than this share of the pane. */
const COLUMN_SHARE = 0.45
/** The most important ranks (liquidation, stop, entry) are never folded into "N orders". */
const NEVER_FOLD = 3
/** Spots with one `mergeKey` whose first places are this close are one spot. */
const SAME_SPOT = 20
/**
 * A pane narrower and lower than this, as on a small phone, shows few labels: the candles would
 * stand behind them. The ones farthest from the price go into "+n more labels" first; one's own
 * entry, stop and liquidation, the price and every label with a warning stay.
 */
export const SMALL_WIDTH = 420
export const SMALL_HEIGHT = 240
export const SMALL_LABELS = 6

export const isSmallPane = (width: number, height: number) =>
  width < SMALL_WIDTH && height < SMALL_HEIGHT
/** The layout is made for this many spots in view; the best ranked are the ones placed. */
export const MOST_SPOTS = 60
const PADDING = 14
/** The pane's margin no label enters. */
const MARGIN = 2

// ---- level column --------------------------------------------------------------------------------

/** One label of the column before it is placed: one level, or several at the same formatted price. */
export interface LevelRow {
  /** Own levels first, then by rank: the first gives the row its look, id and price. */
  members: readonly LevelLabel[]
  price: number
  rank: number
  keep: boolean
  text: string
  short: string
  /** The form that keeps every warning whole, for when `short` does not fit; null: none. */
  least: string | null
  /** Rows of one name and group, which become "…, 2 orders" when close. Null: never folded. */
  name: string | null
  /** How many rows share the name: the most orders its label can stand for. */
  most: number
  /** Texts by (count, off) for a pane `variantsFor` px wide, filled when first needed. */
  variants: Map<number, string>
  variantsFor: number
}

const lower = (text: string) =>
  /^\p{Lu}\p{Ll}/u.test(text) ? text[0]!.toLowerCase() + text.slice(1) : text

function joined(names: readonly string[]): string {
  const [first = '', ...rest] = names
  const all = [first, ...rest.map(lower)]
  const last = all.pop()!
  return all.length ? `${all.join(', ')} and ${last}` : last
}

const byRank = (a: { rank: number; id: string }, b: { rank: number; id: string }) =>
  a.rank - b.rank || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)

/** The order of the levels of one label: one's own name always comes first. */
export const byName = (a: LevelLabel, b: LevelLabel) =>
  Number(b.kind === 'own') - Number(a.kind === 'own') || byRank(a, b)

/** The levels at one formatted price, by group: levels of different groups stay apart. */
function samePrice(levels: readonly LevelLabel[], format: (price: number) => string) {
  const prices = new Map<string, Map<string, LevelLabel[]>>()
  for (const level of levels) {
    if (!Number.isFinite(level.price)) continue
    const key = format(level.price)
    let groups = prices.get(key)
    if (!groups) prices.set(key, (groups = new Map()))
    const members = groups.get(level.group ?? '')
    if (members) members.push(level)
    else groups.set(level.group ?? '', [level])
  }
  return [...prices.values()].flatMap((groups) => {
    // Levels of no group join the most important group at their price.
    const loose = groups.get('')
    if (loose && groups.size > 1) {
      groups.delete('')
      const best = [...groups.values()].map((g) => g.sort(byRank))
      best.sort((a, b) => byRank(a[0]!, b[0]!))[0]!.push(...loose)
    }
    return [...groups.values()]
  })
}

/** The first name in its shortest form and how many more there are, with every warning. */
function leastName(members: readonly LevelLabel[]): string | null {
  if (!members.some((m) => m.least !== undefined || m.warn !== undefined)) return null
  const top = members[0]!
  const others = new Set(members.map((m) => m.short)).size - 1
  const more = members.flatMap((m) => (m.warn !== undefined && m.warn !== top.warn ? [m.warn] : []))
  const name = `${top.least ?? top.short}${others > 0 ? ` +${others}` : ''}`
  return [name, ...new Set(more)].join(' · ')
}

/** Sorts by price and merges equal formatted prices. Again when labels or the format change. */
export function prepareLevels(
  levels: readonly LevelLabel[],
  format: (price: number) => string,
): LevelRow[] {
  const orders = new Map<string, number>()
  const rows = samePrice(levels, format).map((group): LevelRow => {
    const members = group.sort(byName)
    const top = members[0]!
    const names = (of: (l: LevelLabel) => string) => joined([...new Set(members.map(of))])
    const name =
      members.length === 1 && top.fold && top.rank > NEVER_FOLD
        ? JSON.stringify([top.group, top.kind, top.text])
        : null
    if (name !== null) orders.set(name, (orders.get(name) ?? 0) + 1)
    return {
      members,
      price: top.price,
      rank: Math.min(...members.map((m) => m.rank)),
      keep: members.some((m) => m.keep),
      text: names((m) => m.text),
      short: names((m) => m.short),
      least: leastName(members),
      name,
      most: 1,
      variants: new Map(),
      variantsFor: 0,
    }
  })
  for (const row of rows) if (row.name !== null) row.most = orders.get(row.name)!
  return rows.sort((a, b) => b.price - a.price || byRank(a.members[0]!, b.members[0]!))
}

const ARROWS = [' ↓', '', ' ↑']

/** The widest text of a label box in a pane this wide: within its share, with room for leaders. */
const widest = (width: number) =>
  Math.min(Math.floor(width * COLUMN_SHARE), width - EDGE - LEADER - 4) - PADDING
/** The room of a warning's shortest form: the pane's, past the column's share. */
const whole = (width: number) => width - EDGE - LEADER - 4 - PADDING

/** Cuts a text to the room, with an ellipsis: only for a name no pane this narrow can hold. */
function cut(text: string, room: number, measure: Measure): string {
  let end = text.length
  while (end > 1 && measure(`${text.slice(0, end)}…`) > room) end--
  return `${text.slice(0, end)}…`
}

function variant(
  row: LevelRow,
  count: number,
  width: number,
  off: number,
  measure: Measure,
): string {
  const compact = width < COMPACT_WIDTH
  const key = count * 4 + off + 1
  if (row.variantsFor !== width) {
    row.variantsFor = width
    row.variants.clear()
  }
  let text = row.variants.get(key)
  if (text !== undefined) return text
  const room = widest(width)
  const arrow = ARROWS[off + 1]!
  // Which form fits is asked with an arrow and the most orders, whether there are any or not: one
  // name then has one form, and the column's width holds it.
  const spare = Math.max(measure(ARROWS[0]!), measure(ARROWS[2]!))
  const fits = (name: string, orders: string) => measure(name + orders) + spare <= room
  const most = count > 1 ? `, ${row.most} orders` : ''
  let name = compact ? row.short : row.text
  if (!fits(name, most)) name = row.short
  const others = new Set(row.members.map((m) => m.short)).size - 1
  if (!fits(name, most) && others > 0) name = `${row.members[0]!.short} +${others}`
  const orders = count > 1 ? `, ${count} orders` : ''
  // A warning is never cut: the name gets shorter, and then the column wider.
  let limit = room
  if (row.least !== null && !fits(name, most)) {
    name = row.least
    limit = whole(width)
  }
  // The arrow stays on a cut name: it says that the level is off the pane.
  text =
    measure(name + orders) + spare <= limit
      ? name + orders
      : cut(name + orders, limit - spare, measure)
  text += arrow
  row.variants.set(key, text)
  return text
}

/**
 * The column's width for these labels, whether or not they are placed now: it sets the room right
 * of the newest candle, which must not change while the chart is panned.
 */
export function columnWidth(rows: readonly LevelRow[], width: number, measure: Measure): number {
  let most = 0
  for (const row of rows) {
    for (const off of [1, -1]) {
      most = Math.max(most, measure(variant(row, 1, width, off, measure)))
      if (row.most > 1) most = Math.max(most, measure(variant(row, row.most, width, off, measure)))
    }
  }
  return most === 0 ? 0 : Math.ceil(most) + PADDING
}

export interface ColumnView {
  /** The plot's width and the price pane's height. */
  width: number
  height: number
  /** The current price: which levels outside the pane are near enough to be shown. */
  current: number | null
  /** A price's height in the pane, outside it included; null without a scale. */
  toY: (price: number) => number | null
  measure: Measure
  /** Boxes no label should cover; the levels that must stay win over them. */
  reserved: readonly Box[]
  /** The library's logo, which nothing covers. */
  logo?: Box | null
  /** What the last layout decided per level id, kept by the caller; written here. */
  held?: Map<string, number>
  /** `columnWidth` of these rows at this width, when the caller has it already. */
  column?: number
}

/** One placed label of the column. */
export interface ColumnSlot {
  /** Index in the prepared rows. */
  row: number
  /** How many orders of one name it stands for. */
  count: number
  x: number
  y: number
  w: number
  h: number
  text: string
  /** 1: the level is above the pane, -1: below. */
  off: number
  /** The height of the level itself. */
  lineY: number
  /** Whether a line leads from the level's height to the label. */
  leader: boolean
  /** With a leader: the left edge of the widest label it passes. */
  passes: number
}

/** The column, written in place so that laying it out again makes no new arrays. */
export interface Column {
  /** The first `length` are placed, from the highest price down. */
  slots: ColumnSlot[]
  length: number
  /** Levels without room. Levels far outside the pane are not counted. */
  dropped: number
  /** Each prepared row's slot, or `LOST`, or `UNSHOWN`; rows folded into one share its slot. */
  into: Int32Array
  /** The row each row was folded into, or -1. */
  folded: Int32Array
  /** Per row: above the pane 1, below -1. */
  offs: Int8Array
  /** Per row: whether the last layout placed it. */
  before: Uint8Array
  /** The part of the pane the labels may use. */
  top: number
  bottom: number
  size: number
  rows: Int32Array
  counts: Int32Array
  keeps: Uint8Array
  heights: Float64Array
  groupStart: Int32Array
  groupSum: Float64Array
  groupTop: Float64Array
}

export function createColumn(size: number): Column {
  return {
    slots: Array.from({ length: size }, () => ({
      row: 0,
      count: 1,
      x: 0,
      y: 0,
      w: 0,
      h: 0,
      text: '',
      off: 0,
      lineY: 0,
      leader: false,
      passes: 0,
    })),
    length: 0,
    dropped: 0,
    into: new Int32Array(size),
    folded: new Int32Array(size),
    offs: new Int8Array(size),
    before: new Uint8Array(size),
    top: 0,
    bottom: 0,
    size,
    rows: new Int32Array(size),
    counts: new Int32Array(size),
    keeps: new Uint8Array(size),
    heights: new Float64Array(size),
    groupStart: new Int32Array(size + 1),
    groupSum: new Float64Array(size),
    groupTop: new Float64Array(size),
  }
}

/** In `Column.into`: a level that should show but has no room. */
export const LOST = -2
/** In `Column.into`: a level that is not to be shown, such as one far off the pane. */
export const UNSHOWN = -1

// Bits of `ColumnView.held`.
const LISTED = 1
const OFF = 2
const FOLDED = 4
const PLACED = 8

const fit = (room: number, height: number) => Math.max(0, Math.floor((room + GAP) / (height + GAP)))

function shown(row: LevelRow, current: number | null, listed: boolean): boolean {
  if (row.keep) return true
  const limit = listed ? NEAR + NEAR_SLACK : NEAR
  const near = current !== null && Math.abs(row.price - current) <= limit * Math.abs(current)
  return row.members.some(
    (m) => m.kind === 'own' || (near && (m.kind === 'count' || m.kind === 'plan')),
  )
}

/**
 * Removes the least important of the rows that may (or may not) be kept. Of equal rank, the one
 * farthest from the current price goes, one placed last time counting a little nearer, so that
 * two do not swap on every tick. Levels to keep go by id alone: which of two stops shows must not
 * follow the price.
 */
function dropOne(
  out: Column,
  rows: readonly LevelRow[],
  length: number,
  keep: boolean,
  currentY: number | null,
  byDistance = false,
): number {
  let worst = -1
  let rank = -Infinity
  let distance = -Infinity
  for (let i = 0; i < length; i++) {
    const row = rows[out.rows[i]!]!
    if (!!out.keeps[i] !== keep) continue
    const own = byDistance ? 0 : row.rank
    const far =
      keep || currentY === null
        ? 0
        : Math.abs(out.heights[i]! - currentY) - (out.before[out.rows[i]!] ? 2 * SLACK : 0)
    // Ties by id, so that it does not depend on the order the prices happen to be in.
    const later =
      far > distance ||
      (far === distance && row.members[0]!.id > rows[out.rows[worst]!]!.members[0]!.id)
    if (own > rank || (own === rank && later)) {
      worst = i
      rank = own
      distance = far
    }
  }
  if (worst < 0) return length
  out.rows.copyWithin(worst, worst + 1, length)
  out.counts.copyWithin(worst, worst + 1, length)
  out.keeps.copyWithin(worst, worst + 1, length)
  out.heights.copyWithin(worst, worst + 1, length)
  return length - 1
}

/**
 * Places the column: right-aligned against the axis, always in price order, pushed apart as a
 * group around the mean of their heights, inside the pane and clear of the reserved boxes.
 */
export function layoutColumn(rows: readonly LevelRow[], view: ColumnView, out: Column): Column {
  const { width, height, current, measure, held } = view
  out.length = 0
  out.dropped = 0
  out.into.fill(UNSHOWN)
  out.folded.fill(-1)

  const small = isSmallPane(width, height)
  const stays = (row: LevelRow) =>
    small
      ? row.members.some((m) => m.stays || m.kind === 'price' || m.warn !== undefined)
      : row.keep

  let length = 0
  let keeps = 0
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i]!
    const y = view.toY(row.price)
    if (y === null) continue
    if (!Number.isFinite(y)) {
      if (row.keep) out.into[i] = LOST
      continue
    }
    const id = row.members[0]!.id
    const was = held?.get(id) ?? 0
    const slack = was & LISTED ? SLACK : 0
    if ((y < -slack || y > height + slack) && !shown(row, current, slack > 0)) {
      held?.set(id, 0)
      continue
    }
    out.before[i] = was & PLACED ? 1 : 0
    const inset = was & OFF ? SLACK : 0
    const off = y < inset ? 1 : y > height - inset ? -1 : 0
    out.offs[i] = off
    out.into[i] = LOST

    let same = -1
    if (row.name !== null) {
      const reach = LEVEL_HEIGHT + (was & FOLDED ? SLACK : 0)
      for (let j = 0; j < length && same < 0; j++) {
        if (rows[out.rows[j]!]!.name === row.name && Math.abs(out.heights[j]! - y) < reach) same = j
      }
    }
    held?.set(id, LISTED | (off ? OFF : 0) | (same >= 0 ? FOLDED : 0))
    if (same >= 0) {
      out.counts[same] = out.counts[same]! + 1
      out.folded[i] = out.rows[same]!
      // The one label must stay if any level it stands for must.
      if (stays(row) && !out.keeps[same]) {
        out.keeps[same] = 1
        keeps++
      }
      continue
    }
    out.rows[length] = i
    out.counts[length] = 1
    out.keeps[length] = stays(row) ? 1 : 0
    out.heights[length] = y
    if (stays(row)) keeps++
    length++
  }

  // Reserved boxes that reach into the column shorten it from their end of the pane, unless the
  // levels that must stay would not fit then; the logo always does.
  let top = MARGIN
  let bottom = height - MARGIN
  const left = width - EDGE - (view.column ?? columnWidth(rows, width, measure))
  const shorten = (box: Box) => {
    if (box.x + box.w + GAP <= left) return
    if (box.y + box.h / 2 < height / 2) top = Math.max(top, box.y + box.h + GAP)
    else bottom = Math.min(bottom, box.y - GAP)
  }
  if (view.logo) shorten(view.logo)
  if (view.reserved.length > 0) {
    const bare = { top, bottom }
    for (const box of view.reserved) shorten(box)
    if (keeps > fit(bottom - top, LEVEL_HEIGHT)) ({ top, bottom } = bare)
  }
  out.top = top
  out.bottom = bottom

  const currentY = current === null ? null : view.toY(current)
  const room = bottom - top
  let h = LEVEL_HEIGHT
  let most = fit(room, h)
  const wanted = small ? Math.min(most, Math.max(SMALL_LABELS, keeps)) : most
  while (length > wanted) {
    const next = dropOne(out, rows, length, false, currentY, small)
    if (next === length) break
    length = next
  }
  if (length > most) {
    h = TIGHT_HEIGHT
    most = fit(room, h)
    while (length > most) length = dropOne(out, rows, length, true, currentY)
  }

  // Each label wants its level's height; neighbours that would touch become one group, centred on
  // the mean of those heights and kept inside, until no group touches the one above it.
  const size = (n: number) => n * (h + GAP) - GAP
  const place = (start: number, end: number, sum: number) =>
    Math.min(Math.max(sum / (end - start) - size(end - start) / 2, top), bottom - size(end - start))
  let groups = 0
  for (let i = 0; i < length; i++) {
    out.groupStart[groups] = i
    out.groupSum[groups] = Math.min(Math.max(out.heights[i]!, top + h / 2), bottom - h / 2)
    out.groupTop[groups] = place(i, i + 1, out.groupSum[groups]!)
    groups++
    while (groups > 1) {
      const above = groups - 2
      const start = out.groupStart[above]!
      const mid = out.groupStart[above + 1]!
      if (out.groupTop[above]! + size(mid - start) + GAP <= out.groupTop[above + 1]! + 1e-6) break
      out.groupSum[above] = out.groupSum[above]! + out.groupSum[above + 1]!
      out.groupTop[above] = place(start, i + 1, out.groupSum[above]!)
      groups--
    }
  }

  out.groupStart[groups] = length
  for (let g = 0; g < groups; g++) {
    for (let i = out.groupStart[g]!; i < out.groupStart[g + 1]!; i++) {
      const slot = out.slots[i]!
      const lineY = out.heights[i]!
      slot.row = out.rows[i]!
      slot.count = out.counts[i]!
      slot.off = out.offs[slot.row]!
      slot.text = variant(rows[slot.row]!, slot.count, width, slot.off, measure)
      slot.w = Math.ceil(measure(slot.text)) + PADDING
      slot.h = h
      slot.x = width - EDGE - slot.w
      slot.y = out.groupTop[g]! + (i - out.groupStart[g]!) * (h + GAP)
      slot.lineY = lineY
    }
  }
  out.length = length
  for (let i = 0; i < length; i++) {
    out.into[out.rows[i]!] = i
    const id = rows[out.rows[i]!]!.members[0]!.id
    held?.set(id, (held.get(id) ?? 0) | PLACED)
  }
  for (let r = 0; r < rows.length; r++) {
    if (out.folded[r]! >= 0) out.into[r] = out.into[out.folded[r]!]!
    if (out.into[r] === LOST) out.dropped += rows[r]!.members.length
  }

  // A leader turns left of the widest label it passes on its way, so that it crosses no name.
  for (let i = 0; i < length; i++) {
    const slot = out.slots[i]!
    const centre = slot.y + slot.h / 2
    slot.leader = slot.off === 0 && Math.abs(slot.lineY - centre) > OFF_HEIGHT
    slot.passes = slot.x
    if (!slot.leader) continue
    const from = Math.min(slot.lineY, centre) - 1
    const to = Math.max(slot.lineY, centre) + 1
    for (let j = 0; j < length; j++) {
      const other = out.slots[j]!
      if (other.y < to && other.y + other.h > from) slot.passes = Math.min(slot.passes, other.x)
    }
  }
  return out
}

/** Where the line of a placed level ends: before the leader, or at the pane's edge. */
export const lineEnd = (slot: ColumnSlot, width: number): number =>
  slot.leader ? Math.max(0, slot.passes - LEADER) : width

/** The leader from the end of the level line to the label's left side; empty without one. */
export function leaderPath(slot: ColumnSlot, width: number): Point[] {
  if (!slot.leader) return []
  const centre = slot.y + slot.h / 2
  return [
    { x: lineEnd(slot, width), y: slot.lineY },
    { x: Math.max(0, slot.passes - 4), y: centre },
    { x: slot.x, y: centre },
  ]
}

/**
 * The placed column as the spot labels see it: what they keep clear of, and what gives way to a
 * name that must be read. One's own levels and the price give way to nothing.
 */
export function columnBlocks(rows: readonly LevelRow[], column: Column, width: number) {
  const taken: Box[] = []
  const leaders: Segment[] = []
  const yielding: { box: Box; leaders: Segment[]; slot: number }[] = []
  for (let i = 0; i < column.length; i++) {
    const slot = column.slots[i]!
    const path = leaderPath(slot, width)
    const lines = path.slice(1).map((to, p) => ({ from: path[p]!, to }))
    const stays = rows[slot.row]!.members.some((m) => m.kind === 'own' || m.kind === 'price')
    if (!stays) yielding.push({ box: slot, leaders: lines, slot: i })
    else {
      taken.push(slot)
      leaders.push(...lines)
    }
  }
  return { taken, leaders, yielding }
}

// ---- spot labels ---------------------------------------------------------------------------------

export interface Segment {
  from: Point
  to: Point
}

export interface SpotView {
  width: number
  height: number
  measure: Measure
  /** Boxes taken already: the reserved ones and the level column. */
  taken: readonly Box[]
  /** The strip at the newest candle: free of every label but the ones that name a point there. */
  newest?: Box | null
  /** Leader lines drawn already, which no label may cover. */
  leaders: readonly Segment[]
  /** Taken boxes, with their leader lines, that give way to a label that must be read. */
  yielding?: readonly { box: Box; leaders: readonly Segment[] }[]
  /** A small pane has folded level labels: labels that come after them have no place. */
  levelsFolded?: boolean
  /**
   * Whether a box would cover a candle: its body, or with `bodyOnly` false anything from its high
   * to its low.
   */
  covers?: (box: Box, bodyOnly: boolean) => boolean
}

export interface PlacedSpot extends Box {
  /** The label, or the best ranked of the merged ones. */
  label: SpotLabel
  /** All labels it stands for, the best ranked first. */
  members: readonly SpotLabel[]
  text: string
  leader: Segment | null
}

export interface Spots {
  placed: PlacedSpot[]
  /** How many labels have no room, and which. */
  dropped: number
  lost: SpotLabel[]
  /** Which of `SpotView.yielding` gave way, by index. */
  pushed: number[]
}

const tooClose = (a: Box, b: Box) =>
  a.x < b.x + b.w + GAP && a.x + a.w + GAP > b.x && a.y < b.y + b.h + GAP && a.y + a.h + GAP > b.y

/** Whether a line runs through a box (by more than touching its edge). No allocations. */
export function crosses({ from, to }: Segment, box: Box): boolean {
  const left = box.x + 0.5
  const right = box.x + box.w - 0.5
  const top = box.y + 0.5
  const bottom = box.y + box.h - 0.5
  // Most lines pass nowhere near.
  if (
    Math.max(from.x, to.x) <= left ||
    Math.min(from.x, to.x) >= right ||
    Math.max(from.y, to.y) <= top ||
    Math.min(from.y, to.y) >= bottom
  )
    return false
  // Its bounds overlap the box: it runs through unless all four corners lie on one side of it.
  const dx = to.x - from.x
  const dy = to.y - from.y
  const a = dx * (top - from.y) - dy * (left - from.x)
  const b = dx * (top - from.y) - dy * (right - from.x)
  const c = dx * (bottom - from.y) - dy * (left - from.x)
  const d = dx * (bottom - from.y) - dy * (right - from.x)
  return !((a >= 0 && b >= 0 && c >= 0 && d >= 0) || (a <= 0 && b <= 0 && c <= 0 && d <= 0))
}

export const spotWidth = (label: SpotLabel, text: string, measure: Measure): number => {
  const pill = label.look === 'pill' || label.look === 'hollow'
  const w = Math.ceil(measure(text))
  return pill ? Math.max(22, w + 12) : w + 10
}

interface SpotGroup {
  members: SpotLabel[]
  first: Point | undefined
}

/** Merges spots of one `mergeKey` at one spot; the groups are in rank order. */
function group(spots: readonly SpotLabel[]): SpotGroup[] {
  const groups: SpotGroup[] = []
  const keyed = new Map<string, SpotGroup[]>()
  for (const spot of [...spots].sort(byRank)) {
    if (spot.mergeKey === undefined) {
      groups.push({ members: [spot], first: undefined })
      continue
    }
    const first = spot.places(
      spotWidth(spot, spot.text, () => 0),
      SPOT_HEIGHT,
    )[0]
    let same = keyed.get(spot.mergeKey)
    if (!same) keyed.set(spot.mergeKey, (same = []))
    const near = same.find(
      (g) => first && g.first && Math.hypot(g.first.x - first.x, g.first.y - first.y) <= SAME_SPOT,
    )
    if (near) near.members.push(spot)
    else {
      const made = { members: [spot], first }
      same.push(made)
      groups.push(made)
    }
  }
  return groups
}

/**
 * Places the spot labels by rank, the ones that must be read first: each takes the first of its
 * places that is inside the pane and clear of everything placed, then tries its short text, then is
 * dropped and counted. One that must be read goes on to stand on candles, and last to take the
 * place of a label that yields.
 */
export function layoutSpots(spots: readonly SpotLabel[], view: SpotView): Spots {
  const { width, height, measure } = view
  const placedBoxes: Box[] = []
  const placedLeaders: Segment[] = []
  const out: Spots = { placed: [], dropped: 0, lost: [], pushed: [] }
  const yielding = view.yielding ?? []
  const standing = new Set(yielding.keys())
  const taken: Box[] = []
  const leaders: Segment[] = []
  /** What a label has to keep clear of, with or without the yielding ones. */
  const fill = (withYielding: boolean) => {
    taken.length = 0
    taken.push(...view.taken, ...placedBoxes)
    leaders.length = 0
    leaders.push(...view.leaders, ...placedLeaders)
    if (!withYielding) return
    for (const i of standing) {
      taken.push(yielding[i]!.box)
      leaders.push(...yielding[i]!.leaders)
    }
  }
  fill(true)

  const attempt = (
    label: SpotLabel,
    text: string,
    over = false,
  ): Omit<PlacedSpot, 'members'> | null => {
    const pill = label.look === 'pill' || label.look === 'hollow'
    const w = spotWidth(label, text, measure)
    const h = SPOT_HEIGHT
    const places = label.places(w, h)
    for (let i = 0; i < places.length; i++) {
      const box = { x: places[i]!.x, y: places[i]!.y, w, h }
      // Written so that a place that is not a number is no place.
      const inside =
        box.x >= MARGIN &&
        box.y >= MARGIN &&
        box.x + w <= width - MARGIN &&
        box.y + h <= height - MARGIN
      if (!inside || taken.some((t) => tooClose(box, t))) continue
      const newest = label.atNewest ? null : view.newest
      if (newest && tooClose(box, newest)) continue
      // A pill may hide a wick; a text on a plate no part of a candle.
      if (!over && view.covers?.(box, pill)) continue
      if (leaders.some((line) => crosses(line, box))) continue
      let leader: Segment | null = null
      const target = i > 0 ? (label.leader?.(box) ?? null) : null
      if (target) {
        const to = {
          x: Math.min(Math.max(target.x, box.x), box.x + w),
          y: Math.min(Math.max(target.y, box.y), box.y + h),
        }
        leader = { from: target, to }
        if (taken.some((t) => crosses(leader!, t))) continue
        // A line to a point in the strip has to enter it.
        const into = newest && target.x >= newest.x && target.x <= newest.x + newest.w
        if (newest && !into && crosses(leader, newest)) continue
      }
      if (label.fits?.(box) === false) continue
      return { ...box, label, text, leader }
    }
    return null
  }

  let tried = 0
  const groups = group(spots)
  const must = (g: SpotGroup) => !!g.members[0]!.must
  for (const { members } of [...groups.filter(must), ...groups.filter((g) => !must(g))]) {
    const label = members[0]!
    // Its point is off the pane: nothing to name, and nothing dropped for want of room.
    if (label.places(spotWidth(label, label.text, measure), SPOT_HEIGHT).length === 0) continue
    // Far past what a pane can hold: counted, not tried, so that a zoom out stays smooth.
    if (tried++ >= MOST_SPOTS || (view.levelsFolded && label.afterLevels)) {
      out.dropped += members.length
      out.lost.push(...members)
      continue
    }
    const both =
      members.length === 1
        ? label
        : (label.merge?.(members) ?? { text: joined(members.map((m) => m.text)), short: undefined })
    let placed =
      attempt(label, both.text) ??
      (both.short === undefined ? null : attempt(label, both.short, label.shortOver))
    if (!placed && label.must) {
      placed = attempt(label, both.text, true)
      if (!placed && standing.size > 0) {
        fill(false)
        placed = attempt(label, both.text) ?? attempt(label, both.text, true)
        if (placed) {
          for (const i of standing) {
            const { box, leaders: lines } = yielding[i]!
            const hit =
              tooClose(placed, box) ||
              lines.some((line) => crosses(line, placed!)) ||
              (placed.leader !== null && crosses(placed.leader, box))
            if (!hit) continue
            standing.delete(i)
            out.pushed.push(i)
          }
        }
        fill(true)
      }
    }
    if (!placed) {
      out.dropped += members.length
      out.lost.push(...members)
      continue
    }
    out.placed.push({ ...placed, members })
    placedBoxes.push(placed)
    taken.push(placed)
    if (placed.leader) {
      placedLeaders.push(placed.leader)
      leaders.push(placed.leader)
    }
  }
  return out
}
