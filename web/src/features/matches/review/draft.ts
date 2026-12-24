/**
 * What the member is about to confirm, worked out from the match they opened and what they ticked
 * and chose. Pure. The dialog sends exactly the fills it shows.
 */
import { NOTES_MAX } from '@/features/plans/format'
import type { Match, MatchFill, MatchIn } from '@/lib/matches'

/** null: "none of my plans". */
export type Choice = number | null

export interface Order {
  id: string
  fills: MatchFill[]
  qty: number
  price: number
  /** Its first fill. */
  at: string
  /** Any of its fills is already part of the stored match. */
  linked: boolean
}

/** Stored by an earlier confirmation. */
export const isStored = (match: Match): boolean =>
  match.state === 'update' || match.state === 'confirmed'

export const isLinked = (fill: MatchFill, match: Match): boolean =>
  fill.linked ?? match.state === 'confirmed'

const byTime = (a: MatchFill, b: MatchFill) =>
  Date.parse(a.ts) - Date.parse(b.ts) || a.exec_id.localeCompare(b.exec_id)

export const totalQty = (fills: readonly MatchFill[]): number =>
  Number(fills.reduce((sum, f) => sum + f.qty, 0).toFixed(8))

/** Weighted by quantity. */
export function average(fills: readonly MatchFill[]): number {
  const qty = fills.reduce((sum, f) => sum + f.qty, 0)
  return fills.reduce((sum, f) => sum + f.price * f.qty, 0) / qty
}

/** By order, oldest first. */
export function ordersOf(match: Match, fills: readonly MatchFill[] = match.fills): Order[] {
  const orders = new Map<string, MatchFill[]>()
  for (const f of [...fills].sort(byTime)) {
    orders.set(f.order_id, [...(orders.get(f.order_id) ?? []), f])
  }
  return [...orders].map(([id, of]) => ({
    id,
    fills: of,
    qty: totalQty(of),
    price: average(of),
    at: of[0]!.ts,
    linked: of.some((f) => isLinked(f, match)),
  }))
}

/** A price with more than 8 decimals is an average: rounded to the market's decimals plus two. */
export function shownPrice(value: number, decimals: number): number {
  if (Number(value.toFixed(8)) === value) return value
  return Number(value.toFixed(Math.min(decimals + 2, 8)))
}

/** A price as the field holds it: plain digits, no grouping, no exponent. */
export const fieldText = (value: number): string => value.toFixed(8).replace(/\.?0+$/, '')

export interface Draft {
  entry: MatchFill[]
  exit: MatchFill[]
  /** The chosen plan's own stored match of this trade, when it is another than this one. */
  held: Match | null
  fillPrice: number
  exitPrice: number | null
}

/**
 * The chosen plan's own stored match. A plan in `other_plans` that has one has it in this trade, so
 * its fills must be named too: the API refuses to drop them. A proposal is not stored. Only the
 * linked fills: what is merely offered to that plan was never confirmed.
 */
export function heldBy(match: Match, choice: Choice, all: readonly Match[]): Match | null {
  if (choice === null || choice === match.plan_id) return null
  const held = all.find(
    (m) =>
      m.plan_id === choice &&
      isStored(m) &&
      m.instrument === match.instrument &&
      m.side === match.side,
  )
  if (!held) return null
  const linked = (fills: readonly MatchFill[]) => fills.filter((f) => isLinked(f, held))
  return { ...held, fills: linked(held.fills), exit_fills: linked(held.exit_fills) }
}

function union(a: readonly MatchFill[], b: readonly MatchFill[]): MatchFill[] {
  const ids = new Set(a.map((f) => f.exec_id))
  return [...a, ...b.filter((f) => !ids.has(f.exec_id))].sort(byTime)
}

export const sameFills = (a: readonly MatchFill[], b: readonly MatchFill[]): boolean =>
  a.length === b.length && a.every((f) => b.some((g) => g.exec_id === f.exec_id))

/**
 * The orders of the match that are ticked, by id. For another plan or none, the orders already in
 * the match move together: one of them that is ticked ticks them all.
 */
export function tickedOrders(
  match: Match,
  choice: Choice,
  leftOut: ReadonlySet<string>,
): Set<string> {
  const orders = ordersOf(match)
  const ticked = new Set(orders.filter((o) => !leftOut.has(o.id)).map((o) => o.id))
  if (choice !== match.plan_id && orders.some((o) => o.linked && ticked.has(o.id))) {
    for (const o of orders) if (o.linked) ticked.add(o.id)
  }
  return ticked
}

/** `choice`: the chosen plan, or null. `leftOut`: the unticked orders. */
export function draftFor(
  match: Match,
  choice: Choice,
  leftOut: ReadonlySet<string>,
  all: readonly Match[],
): Draft {
  const ticked = tickedOrders(match, choice, leftOut)
  const own = match.fills.filter((f) => ticked.has(f.order_id)).sort(byTime)
  const held = heldBy(match, choice, all)
  const entry = held ? union(own, held.fills) : own
  const first = entry[0]
  const exits =
    choice === null ? [] : held ? union(match.exit_fills, held.exit_fills) : match.exit_fills
  // An exit from before the entry did not close it: the API refuses it.
  const exit = exits.filter((f) => first !== undefined && Date.parse(f.ts) >= Date.parse(first.ts))

  // The stored prices may have been edited. They belong to the match's plan (after "none of my
  // plans", to the plan it was taken from) and to all of its fills.
  const theirs =
    choice !== null &&
    held === null &&
    (choice === match.plan_id || (match.state === 'none' && choice === match.other_plans[0])) &&
    sameFills(entry, match.fills)
  return {
    entry,
    exit,
    held,
    fillPrice: theirs ? match.fill_price : entry.length ? average(entry) : match.fill_price,
    exitPrice: theirs ? match.exit_price : exit.length ? average(exit) : null,
  }
}

const ids = (fills: readonly MatchFill[]) => fills.map((f) => f.exec_id)

export interface Form {
  fillPrice: number
  exitPrice: number | null
  notes: string
}

export function matchBody(draft: Draft, choice: Choice, form: Form): MatchIn {
  if (choice === null) return { plan_id: null, fills: ids(draft.entry) }
  return {
    plan_id: choice,
    fills: ids(draft.entry),
    exit_fills: ids(draft.exit),
    fill_price: form.fillPrice,
    exit_price: form.exitPrice,
    notes: form.notes.trim() || null,
  }
}

/** Whether confirming with "none of my plans" takes a stored match (and its journal entry) away. */
export const removesMatch = (match: Match, draft: Draft): boolean =>
  // An older API does not say which fills are linked: a stored match then has all of them.
  isStored(match) && !draft.entry.every((f) => f.linked === false)

export interface Changes {
  /** Entry fills that are not in the match the member opened. */
  fills: MatchFill[]
  /** The position was closed since. */
  closed: boolean
  gone: boolean
  /** Confirmed, or its stored prices or notes changed, since: sending now would overwrite that. */
  edited: boolean
}

const NONE: Changes = { fills: [], closed: false, gone: false, edited: false }

/** What the newest list says that the match the member opened does not. */
export function changesSince(match: Match, all: readonly Match[]): Changes {
  const shown = new Map(match.fills.map((f) => [f.exec_id, f]))
  const now = all.find(
    (m) => m.plan_id === match.plan_id && m.fills.some((f) => shown.has(f.exec_id)),
  )
  // Trades without a plan are not all listed, so a missing one says nothing.
  if (!now) return match.state === 'none' ? NONE : { ...NONE, gone: true }
  const fills = now.fills.filter((f) => !shown.has(f.exec_id))
  const closed = match.exit_price === null && now.exit_price !== null
  const confirmed =
    (isStored(now) && !isStored(match)) ||
    now.fills.some((f) => {
      const before = shown.get(f.exec_id)
      return isLinked(f, now) && !(before && isLinked(before, match))
    })
  // With other fills the averages move by themselves; with the same ones only a member moves them.
  const repriced =
    fills.length === 0 &&
    now.fills.length === match.fills.length &&
    (now.fill_price !== match.fill_price ||
      (match.exit_price !== null && now.exit_price !== match.exit_price))
  return {
    fills,
    closed,
    gone: false,
    edited: confirmed || repriced || now.notes !== match.notes,
  }
}

/**
 * Whether the newest list shows what was sent as stored: for a save whose answer got lost. `before`:
 * the match the member had open.
 */
export function wasSaved(before: Match, sent: Match, all: readonly Match[]): boolean {
  const fills = new Set(ids(sent.fills))
  // Without a plan there is nothing to find: only that a stored match is gone says anything.
  if (sent.plan_id === null) {
    return isStored(before) && !all.some((m) => isStored(m) && shares(m, fills))
  }
  return all.some(
    (m) =>
      m.plan_id === sent.plan_id &&
      isStored(m) &&
      sent.fills.every((f) => m.fills.some((g) => g.exec_id === f.exec_id && isLinked(g, m))) &&
      m.notes === sent.notes &&
      m.fill_price === sent.fill_price &&
      m.exit_price === sent.exit_price,
  )
}

export interface TypedNotes {
  text: string
  /** The choice and that plan's stored notes when this was typed. */
  from: Choice | undefined
  theirs: string
}

/**
 * What the notes field holds, and the chosen plan's stored notes that confirming would replace
 * unseen. `theirs`: those stored notes ('' without). Both texts are kept where they fit.
 */
export function notesFor(
  match: Match,
  choice: Choice,
  theirs: string,
  typed: TypedNotes | undefined,
): { text: string; replaced: string | null } {
  const own = choice === match.plan_id
  const asTyped = typed !== undefined && typed.from === choice && typed.theirs === theirs
  let text: string
  if (asTyped) text = typed.text
  else if (own && !typed) text = theirs
  else {
    let mine = typed ? typed.text : (match.notes ?? '')
    // Another plan's notes, put before the member's own, do not travel on.
    if (typed && typed.from !== match.plan_id && typed.theirs) {
      const prefix = `${typed.theirs}\n\n`
      if (mine.startsWith(prefix)) mine = mine.slice(prefix.length)
    }
    const both = `${theirs}\n\n${mine}`
    if (!theirs || mine.includes(theirs)) text = mine
    else if (!mine) text = theirs
    else text = both.length <= NOTES_MAX ? both : mine
  }
  const seen = own && (asTyped || !typed)
  return { text, replaced: theirs && !seen && !text.includes(theirs) ? theirs : null }
}

/** The match as it was just stored: "Change this" starts from here. */
export function savedMatch(match: Match, draft: Draft, choice: Choice, form: Form): Match {
  const none = choice === null
  const entry = draft.entry.map((f) => ({ ...f, linked: !none }))
  const exit = (none ? match.exit_fills : draft.exit).map((f) => ({ ...f, linked: !none }))
  const kept = sameFills(draft.entry, match.fills)
  const others = match.other_plans.filter((id) => id !== choice && id !== match.plan_id)
  const exitPrice = none
    ? kept
      ? match.exit_price
      : exit.length
        ? average(exit)
        : null
    : form.exitPrice
  return {
    ...match,
    plan_id: choice,
    state: none ? 'none' : 'confirmed',
    qty: totalQty(entry),
    fills: entry,
    exit_fills: exit,
    opened_at: entry[0]?.ts ?? match.opened_at,
    fill_price: none ? (kept ? match.fill_price : average(entry)) : form.fillPrice,
    exit_price: exitPrice,
    closed_at: exitPrice === null ? null : match.closed_at,
    notes: none ? match.notes : form.notes.trim() || null,
    // The plan it was taken from comes first.
    other_plans:
      match.plan_id !== null && match.plan_id !== choice ? [match.plan_id, ...others] : others,
  }
}

const shares = (a: Match, fills: ReadonlySet<string>) => a.fills.some((f) => fills.has(f.exec_id))

/** What the newest list knows of the trade the member opened: its plan's match, else any. */
export function latestOf(match: Match, all: readonly Match[]): Match | null {
  const shown = new Set(ids(match.fills))
  return (
    all.find((m) => m.plan_id === match.plan_id && shares(m, shown)) ??
    all.find((m) => shares(m, shown)) ??
    null
  )
}

/** The list after a save, so that the answered match is not offered again before the refetch. */
export function withSaved(all: readonly Match[], saved: Match, leftPlan: number | null): Match[] {
  const fills = new Set(ids(saved.fills))
  const others = all.filter(
    (m) => !shares(m, fills) && m.plan_id !== saved.plan_id && m.plan_id !== leftPlan,
  )
  if (saved.plan_id === null) return others
  return [...others, saved].sort((a, b) => Date.parse(b.opened_at) - Date.parse(a.opened_at))
}

/** Whether the orders can be ticked: not when an older API leaves the new ones unnamed. */
export const canLeaveOut = (match: Match): boolean =>
  ordersOf(match).length > 1 &&
  !(match.state === 'update' && match.fills.every((f) => f.linked === undefined))

export const KEEP_ONE = 'Choose at least one order.'
export const KEEP_LINKED =
  'Keep an order that is already in this match, or choose “None of my plans” for it.'

/** Why the ticked orders cannot be sent for the choice, or null. */
export function orderProblem(match: Match, choice: Choice, ticked: ReadonlySet<string>) {
  if (ticked.size === 0) return KEEP_ONE
  const linked = isStored(match) ? ordersOf(match).filter((o) => o.linked) : []
  const kept = linked.some((o) => ticked.has(o.id))
  return choice === match.plan_id && linked.length > 0 && !kept ? KEEP_LINKED : null
}

/** Ticks or unticks an order: the new set left out, or why it stays as it is. */
export function toggleOrder(
  match: Match,
  choice: Choice,
  leftOut: ReadonlySet<string>,
  id: string,
): { leftOut: Set<string> } | { problem: string } {
  const orders = ordersOf(match)
  const ticked = tickedOrders(match, choice, leftOut)
  const group =
    choice !== match.plan_id && orders.find((o) => o.id === id)?.linked
      ? orders.filter((o) => o.linked).map((o) => o.id)
      : [id]
  const tick = !ticked.has(id)
  for (const one of group) {
    if (tick) ticked.add(one)
    else ticked.delete(one)
  }
  const problem = orderProblem(match, choice, ticked)
  if (problem && !tick) return { problem }
  return { leftOut: new Set(orders.map((o) => o.id).filter((o) => !ticked.has(o))) }
}
