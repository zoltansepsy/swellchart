/** The open Bybit positions as chart lines, tags, a sentence and hover texts. Pure. */
import { signedText } from '@/features/account/format'
import type { ChartPosition } from '@/features/account/queries'
import { sizeText, stampText } from '@/features/account/text'
import type { PriceTag, Tone } from '@/features/chart/overlays/types'
import { pctFrom } from '@/features/scenarios/format'
import type { MarginMode } from '@/lib/account'
import { formatPct, formatPrice } from '@/lib/format'

export type PositionPart = 'entry' | 'stop' | 'tp' | 'liq'

export interface PositionLine {
  id: string
  kind: PositionPart
  price: number
  tone: Tone
  dash: readonly number[]
  width: number
  label: string
}

export interface DrawOptions {
  /** When it was read, if that is old. */
  asOf: string | null
  marginMode: MarginMode | null
  decimals: number
}

export interface PositionDrawing {
  lines: PositionLine[]
  tags: PriceTag[]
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
const estimated = (mode: MarginMode | null) => mode === 'cross' || mode === 'portfolio'

/** In hedge mode both sides can be open, so every label names its side. */
const hedged = (p: ChartPosition) => p.position_idx !== 0

const noStop = (p: ChartPosition) => !p.exits.some((e) => e.kind === 'stop')

const oldSuffix = (o: DrawOptions) => (o.asOf === null ? '' : ' · old')

/** The exit nearest the entry, the one that would be reached first. */
function nearest(exits: readonly Exit[], entry: number): Exit | undefined {
  return [...exits].sort((a, b) => Math.abs(a.price - entry) - Math.abs(b.price - entry))[0]
}

export function positionDrawing(
  positions: readonly ChartPosition[],
  o: DrawOptions,
): PositionDrawing {
  const lines: PositionLine[] = []
  const tags: PriceTag[] = []
  for (const p of positions) {
    const id = (part: PositionPart, n: number) => `pos:${p.symbol}:${p.position_idx}:${part}${n}`
    const side: Tone = p.side === 'long' ? 'bull' : 'bear'
    const tone = (t: Tone): Tone => (o.asOf === null ? t : 'muted')
    const word = hedged(p) ? `Bybit ${p.side}` : 'Bybit'
    const add = (
      kind: PositionPart,
      n: number,
      price: number,
      color: Tone,
      dash: readonly number[],
      width: number,
      label: string,
    ) => lines.push({ id: id(kind, n), kind, price, tone: tone(color), dash, width, label })
    const tag = (part: PositionPart, price: number, color: Tone, label: string) =>
      tags.push({
        id: `pos-${p.symbol}-${p.position_idx}-${part}`,
        price,
        tone: tone(color),
        // The price follows the label on the axis.
        label: o.asOf === null ? label : `${label} (old)`,
        priority: 15,
      })

    const stopNote = noStop(p) ? (p.trailing ? ' · no fixed stop' : ' · no stop') : ''
    const age = o.asOf === null ? '' : ` · as of ${stampText(o.asOf)}`
    add(
      'entry',
      0,
      p.entry_price,
      side,
      [],
      2,
      `Bybit ${p.side} ${sizeText(p.qty, p.symbol)}${stopNote}${age}`,
    )
    tag('entry', p.entry_price, side, 'Bybit')

    const exits = (
      kind: 'stop' | 'take_profit',
      part: 'stop' | 'tp',
      color: Tone,
      name: string,
    ) => {
      const found = groupExits(p, kind, o.decimals)
      found.forEach((e, n) => {
        const size = e.qty === null ? '' : ` ${sizeText(e.qty, p.symbol)}`
        add(part, n, e.price, color, [10, 4], 2, `${word} ${name}${size}${oldSuffix(o)}`)
      })
      const first = nearest(found, p.entry_price)
      if (first) tag(part, first.price, color, `Bybit ${name}`)
    }
    exits('stop', 'stop', 'invalidation', 'stop')
    exits('take_profit', 'tp', 'target', 'TP')

    if (p.liq_price !== null) {
      const about = estimated(o.marginMode) ? ' ≈' : ''
      add('liq', 0, p.liq_price, 'invalidation', [2, 3], 1, `${word} liq${about}${oldSuffix(o)}`)
      tag('liq', p.liq_price, 'invalidation', 'Bybit liq')
    }
  }
  return { lines, tags }
}

/** The screen reader's sentence for what is drawn. */
export function positionSummary(
  positions: readonly ChartPosition[],
  o: DrawOptions,
): string | null {
  if (positions.length === 0) return null
  const price = (n: number) => formatPrice(n, o.decimals)
  const sentences = positions.map((p) => {
    const covers = (e: Exit) =>
      e.qty === null ? 'for the whole position' : `for ${sizeText(e.qty, p.symbol)}`
    const parts = [`${p.side} ${sizeText(p.qty, p.symbol)} from ${price(p.entry_price)}`]
    const stops = groupExits(p, 'stop', o.decimals)
    for (const e of stops) parts.push(`stop ${price(e.price)} ${covers(e)}`)
    if (stops.length === 0) parts.push(p.trailing ? 'no fixed stop, a trailing stop' : 'no stop')
    for (const e of groupExits(p, 'take_profit', o.decimals))
      parts.push(`take-profit ${price(e.price)} ${covers(e)}`)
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
function result(p: ChartPosition, qty: number, price: number): string | null {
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
    if (noStop(p)) {
      facts.push(p.trailing ? 'No fixed stop: a trailing stop only.' : 'No stop on this position.')
    } else if (p.trailing) facts.push('It also has a trailing stop.')
  } else if (part === 'liq') {
    if (p.liq_price === null) return []
    level = p.liq_price
    facts = [
      estimated(o.marginMode) ? `Bybit's estimate: ${o.marginMode} margin` : 'Reported by Bybit',
    ]
  } else {
    const exit = groupExits(p, part === 'stop' ? 'stop' : 'take_profit', o.decimals)[n]
    if (!exit) return []
    level = exit.price
    facts = [
      exit.qty === null ? 'closes the whole position' : `closes ${sizeText(exit.qty, p.symbol)}`,
    ]
    const made = result(p, exit.qty ?? p.qty, exit.price)
    if (made) facts.push(`About ${made} if it is hit, before fees`)
  }
  const lines = [`Bybit position · ${PART_NAMES[part]}`, price(level)]
  if (part === 'stop' || part === 'tp') lines[1] = `${price(level)} · ${facts.shift()}`
  lines.push(...facts)
  if (o.lastClose) lines.push(`${formatPct(pctFrom(level, o.lastClose), 1)} from the last close`)
  if (o.asOf !== null) lines.push(`Read ${stampText(o.asOf)}, old`)
  return lines
}
