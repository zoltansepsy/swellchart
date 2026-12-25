/** The trend filter's words. It is risk control: nothing here says what to trade. */
import { baseSymbol } from '@/features/gaps/chart/markets'
import type { TrendFilter, TrendHistory, TrendRun } from '@/lib/trendFilter'

export const isFlat = (sizeLimit: number) => sizeLimit === 0

/** As `percent` in backend/src/swellchart/trend/text.py. */
export function limitText(x: number): string {
  if (x === 0) return '0%'
  if (x < 0.01) return 'under 1%'
  return `${Math.round(x * 100)}%`
}

const day = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })

/** "24 Dec", in UTC. */
export const utcDay = (iso: string) => day.format(new Date(iso))

export function badgeText(data: TrendFilter): string {
  const state = data.state
  if (!state) return 'Trend filter: not ready'
  if (isFlat(state.size_limit)) return 'Trend filter: flat · stand aside on the long side'
  return (
    `Trend filter: up (${state.votes_up} of ${data.look_back_days.length}) · ` +
    `size limit ${limitText(state.size_limit)}`
  )
}

/** Whether an instrument key such as BTCUSDT@binance-spot is a Bitcoin series. */
export const isBitcoinKey = (key: string) => baseSymbol(key.split('@')[0]!) === 'BTC'

const DAY_MS = 86_400_000

/**
 * The run in force at a time: null before the first one, and from a day after the newest daily close
 * the history reaches, when the next day's state is due.
 */
export function runAt(history: TrendHistory, iso: string): TrendRun | null {
  const at = Date.parse(iso)
  if (!history.through || at >= Date.parse(history.through) + DAY_MS) return null
  return history.runs.findLast((run) => Date.parse(run.known_from) <= at) ?? null
}

function list(numbers: number[]): string {
  return numbers.length < 2
    ? numbers.join('')
    : `${numbers.slice(0, -1).join(', ')} and ${numbers.at(-1)}`
}

export function explanation(data: TrendFilter): string[] {
  return [
    `Once a day it compares Bitstamp’s latest daily close with the closes ${list(data.look_back_days)} days earlier. The more of them it is above, the higher the score. When price has swung more than usual, the limit is lowered.`,
    'The size limit is the largest long position the filter allows, as a share of your account and without leverage. Flat means: stand aside on the long side. It says nothing about shorts and does not predict price.',
    'The strip under the daily and weekly chart shows the trend score’s history, as computed now: a thin line is flat, a low bar is half, a high bar is full. A weekly bar shows the state at its end.',
    'It does not change your wave counts, plans or sizes.',
  ]
}
