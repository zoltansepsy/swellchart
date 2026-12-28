/** The open Bybit positions as chart levels, a sentence and the texts of their cards. Pure. */
import { signedText } from '@/features/account/format'
import type { ChartPosition } from '@/features/account/queries'
import { sizeText, stampText } from '@/features/account/text'
import type { LevelLabel, LevelLine } from '@/features/chart/overlays/labels/types'
import type { Tone } from '@/features/chart/overlays/types'
import { leastLabel, positionLabel } from '@/features/help/terms'
import { pctFrom } from '@/features/scenarios/format'
import type { MarginMode } from '@/lib/account'
import { formatPct, formatPrice } from '@/lib/format'

export type PositionPart = 'entry' | 'stop' | 'tp' | 'liq'

export interface DrawOptions {
  /** When it was read, if that is old. */
  asOf: string | null
  marginMode: MarginMode | null
  decimals: number
}

/** One line for the exits of one kind at one shown price. `qty` null: the whole position. */
export interface Exit {
  price: number
  qty: number | null
}

export function groupExits(
  p: ChartPosition,
  kind: 'stop' | 'take_profit',
  decimals: number,
): Exit[] {
  const groups = new Map<string, Exit>()
  for (const exit of p.exits) {
    if (exit.kind !== kind) continue
    const key = formatPrice(exit.price, decimals)
    const held = groups.get(key)
    if (!held) groups.set(key, { price: exit.price, qty: exit.qty })
    else held.qty = held.qty === null || exit.qty === null ? null : held.qty + exit.qty
  }
  // Sizes that add up to the position close all of it.
  return [...groups.values()].map((e) =>
    e.qty !== null && e.qty >= p.qty - 1e-9 ? { ...e, qty: null } : e,
  )
}

/** Cross and portfolio margin: the liquidation price moves with the rest of the account. */
export const estimated = (mode: MarginMode | null) => mode === 'cross' || mode === 'portfolio'

/** In hedge mode both sides can be open, so every label names its side. */
const hedged = (p: ChartPosition) => p.position_idx !== 0

const noStop = (p: ChartPosition) => !p.exits.some((e) => e.kind === 'stop')

const oldSuffix = (o: DrawOptions) => (o.asOf === null ? '' : ' · old')

/** A level's warning, without the dot before it; nothing without one. */
const warning = (suffix: string) => (suffix ? { warn: suffix.slice(3) } : {})

/**
 * What each exit of one kind closes when the price reaches it: the ones before it (the API sends
 * them in the order they are reached) have closed their part by then. `rest`: less than it says.
 */
export function closedBy(exits: readonly Exit[], qty: number): { closes: number; rest: boolean }[] {
  let left = qty
  return exits.map((e) => {
    const closes = Math.max(0, Math.min(e.qty ?? left, left))
    const rest = left < qty - 1e-9 && (e.qty === null || e.qty > left + 1e-9)
    // Without the tail of adding decimals up.
    left = Number((left - closes).toFixed(8))
    return { closes, rest }
  })
}

// One's own before all else: a take profit too before the price and any count's or plan's level.
const RANK: Record<PositionPart, number> = { liq: 1, stop: 2, entry: 3, tp: 3.5 }

/**
 * The levels of the open positions, for the label layout. Its `short` keeps every warning: on a
 * phone it is all the chart says.
 */
export function positionLevels(positions: readonly ChartPosition[], o: DrawOptions): LevelLabel[] {
  const levels: LevelLabel[] = []
  for (const p of positions) {
    const side = hedged(p) ? p.side : undefined
    const age = o.asOf === null ? '' : ` · as of ${stampText(o.asOf)}`
    const add = (
      part: PositionPart,
      n: number,
      price: number,
      tone: Tone,
      line: LevelLine,
      text: string,
      short: string,
      least: string,
      suffix: string,
    ) =>
      levels.push({
        id: `pos:${p.symbol}:${p.position_idx}:${part}${n}`,
        kind: 'own',
        price,
        text,
        short,
        least,
        ...warning(suffix),
        tone: o.asOf === null ? tone : 'muted',
        rank: RANK[part],
        // The two take profits the price gets to first; entry, stop and liquidation always.
        keep: part !== 'tp' || n < 2,
        stays: part === 'stop' || part === 'liq',
        group: `${p.symbol}:${p.position_idx}`,
        fold: part === 'tp',
        line,
        lineWidth: part === 'liq' ? 1 : 2,
      })

    const stopNote = noStop(p)
      ? p.trailing
        ? ' · no fixed stop'
        : ' · no stop'
      : p.stop_covers_all
        ? ''
        : ' · stop for part'
    add(
      'entry',
      0,
      p.entry_price,
      p.side === 'long' ? 'bull' : 'bear',
      'solid',
      `${positionLabel('your-entry', side)}, ${p.side} ${sizeText(p.qty, p.symbol)}${stopNote}${age}`,
      `${positionLabel('your-entry', side)}${stopNote}${oldSuffix(o)}`,
      `${leastLabel('your-entry', side)}${stopNote}${oldSuffix(o)}`,
      `${stopNote}${oldSuffix(o)}`,
    )

    const exits = (
      kind: 'stop' | 'take_profit',
      part: 'stop' | 'tp',
      term: 'your-stop' | 'your-take-profit',
      tone: Tone,
    ) => {
      groupExits(p, kind, o.decimals).forEach((e, n) => {
        const size = e.qty === null ? '' : ` ${sizeText(e.qty, p.symbol)}`
        add(
          part,
          n,
          e.price,
          tone,
          'dashed',
          `${positionLabel(term, side)}${size}${oldSuffix(o)}`,
          `${positionLabel(term, side, true)}${oldSuffix(o)}`,
          `${leastLabel(term, side)}${oldSuffix(o)}`,
          oldSuffix(o),
        )
      })
    }
    exits('stop', 'stop', 'your-stop', 'invalidation')
    exits('take_profit', 'tp', 'your-take-profit', 'target')

    if (p.liq_price !== null) {
      const about = estimated(o.marginMode) ? ' ≈' : ''
      add(
        'liq',
        0,
        p.liq_price,
        'invalidation',
        'dotted',
        `${positionLabel('your-liquidation', side)}${about}${oldSuffix(o)}`,
        `${positionLabel('your-liquidation', side, true)}${about}${oldSuffix(o)}`,
        `${leastLabel('your-liquidation', side)}${about}${oldSuffix(o)}`,
        oldSuffix(o),
      )
    }
  }
  return levels
}

/** The screen reader's sentence for what is drawn. */
export function positionSummary(
  positions: readonly ChartPosition[],
  o: DrawOptions,
): string | null {
  if (positions.length === 0) return null
  const price = (n: number) => formatPrice(n, o.decimals)
  const sentences = positions.map((p) => {
    const parts = [`${p.side} ${sizeText(p.qty, p.symbol)} from ${price(p.entry_price)}`]
    const exits = (kind: 'stop' | 'take_profit', name: string) => {
      const found = groupExits(p, kind, o.decimals)
      const closed = closedBy(found, p.qty)
      found.forEach((e, n) => {
        const { closes, rest } = closed[n]!
        const size = sizeText(closes, p.symbol)
        const what =
          closes === 0
            ? 'for a position already closed by then'
            : rest
              ? `for the rest, ${size}`
              : e.qty === null
                ? 'for the whole position'
                : `for ${size}`
        parts.push(`${name} ${price(e.price)} ${what}`)
      })
      return found.length
    }
    if (exits('stop', 'stop') === 0) {
      parts.push(p.trailing ? 'no fixed stop, a trailing stop' : 'no stop')
    }
    exits('take_profit', 'take-profit')
    if (p.liq_price !== null) {
      const about = estimated(o.marginMode) ? 'about ' : ''
      parts.push(`liquidation ${about}${price(p.liq_price)}`)
    }
    return `Bybit position: ${parts.join(', ')}.`
  })
  const old = o.asOf === null ? '' : ` As read ${stampText(o.asOf)}: it may have changed.`
  return `${sentences.join(' ')}${old}`
}

export interface PositionHit {
  symbol: string
  idx: number
  part: PositionPart
  n: number
}

export function parsePositionHit(id: unknown): PositionHit | null {
  if (typeof id !== 'string') return null
  const m = /^pos:([^:]+):(\d+):(entry|stop|tp|liq)(\d+)$/.exec(id)
  return m
    ? { symbol: m[1]!, idx: Number(m[2]), part: m[3] as PositionPart, n: Number(m[4]) }
    : null
}

/** What closing `qty` at `price` would make, before fees; null when the coin is not dollars. */
export function result(p: ChartPosition, qty: number, price: number): string | null {
  if (p.settle_coin !== 'USDT' && p.settle_coin !== 'USDC') return null
  const move = p.side === 'long' ? price - p.entry_price : p.entry_price - price
  return signedText(move * qty, p.settle_coin)
}

const PART_NAMES: Record<PositionPart, string> = {
  entry: 'Entry',
  stop: 'Stop',
  tp: 'Take-profit',
  liq: 'Liquidation',
}

/** The hover card's lines. Empty when the line is no longer there. */
export function describePositionHit(
  p: ChartPosition,
  part: PositionPart,
  n: number,
  o: DrawOptions & { lastClose: number | null },
): string[] {
  const price = (v: number) => formatPrice(v, o.decimals)
  let level: number
  let facts: string[]
  if (part === 'entry') {
    level = p.entry_price
    facts = [`${p.side === 'long' ? 'Long' : 'Short'} ${sizeText(p.qty, p.symbol)}`]
    if (!noStop(p) && p.trailing) facts.push('It also has a trailing stop.')
  } else if (part === 'liq') {
    if (p.liq_price === null) return []
    level = p.liq_price
    facts = [
      estimated(o.marginMode) ? `Bybit's estimate: ${o.marginMode} margin` : 'Reported by Bybit',
    ]
  } else {
    const found = groupExits(p, part === 'stop' ? 'stop' : 'take_profit', o.decimals)
    const exit = found[n]
    if (!exit) return []
    const { closes, rest } = closedBy(found, p.qty)[n]!
    level = exit.price
    const size = sizeText(closes, p.symbol)
    facts = [
      closes === 0
        ? 'the position is closed before it'
        : rest
          ? `closes the rest, ${size}`
          : exit.qty === null
            ? 'closes the whole position'
            : `closes ${size}`,
    ]
    const made = closes === 0 ? null : result(p, closes, exit.price)
    if (made) facts.push(`About ${made} if it is hit, before fees`)
  }
  const lines = [`Bybit position · ${PART_NAMES[part]}`, price(level)]
  if (part === 'stop' || part === 'tp') lines[1] = `${price(level)} · ${facts.shift()}`
  lines.push(...facts)
  if (o.lastClose) lines.push(`${formatPct(pctFrom(level, o.lastClose), 1)} from the last close`)
  return lines
}

/** The hover card's warnings: shown before everything else, and never left out. */
export function positionWarnings(p: ChartPosition, part: PositionPart, o: DrawOptions): string[] {
  const warnings: string[] = []
  if (part === 'entry') {
    if (noStop(p)) {
      warnings.push(
        p.trailing ? 'No fixed stop: a trailing stop only.' : 'No stop on this position.',
      )
    } else if (!p.stop_covers_all) warnings.push('The stop covers only part of the position.')
  }
  if (o.asOf !== null) warnings.push(`Read ${stampText(o.asOf)}, old`)
  return warnings
}
