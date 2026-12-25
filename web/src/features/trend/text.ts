/** The trend filter's words. It is risk control: nothing here says what to trade. */
import type { TrendFilter } from '@/lib/trendFilter'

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

function list(numbers: number[]): string {
  return numbers.length < 2
    ? numbers.join('')
    : `${numbers.slice(0, -1).join(', ')} and ${numbers.at(-1)}`
}

export function explanation(data: TrendFilter): string[] {
  return [
    `Once a day it compares Bitstamp’s latest daily close with the closes ${list(data.look_back_days)} days earlier. The more of them it is above, the higher the score. When price has swung more than usual, the limit is lowered.`,
    'The size limit is the largest long position the filter allows, as a share of your account and without leverage. Flat means: stand aside on the long side. It says nothing about shorts and does not predict price.',
    'It does not change your wave counts, plans or sizes.',
  ]
}
