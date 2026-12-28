/** A road map in words. Pure. */
import type { CancelLevel, RoadMap, RoadMapStage } from '@/lib/roadMaps'

const prices = new Intl.NumberFormat('en-US', { maximumFractionDigits: 8 })
export const priceText = (price: number) => prices.format(price)

const short = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 })

/** 31,000 → "31k", 126,199.63 → "126.2k", 2,700 → "2.7k". */
export function shortPrice(price: number): string {
  if (price >= 1_000_000) return `${short.format(price / 1_000_000)}M`
  if (price >= 1000) return `${short.format(price / 1000)}k`
  return priceText(price)
}

type Zone = Pick<RoadMapStage, 'low' | 'high'>

export function zoneText(zone: Zone, format: (price: number) => string = priceText): string {
  if (zone.low !== null && zone.high !== null) return `${format(zone.low)}–${format(zone.high)}`
  if (zone.low !== null) return `above ${format(zone.low)}`
  return `below ${format(zone.high!)}`
}

/** "down to 31,000–33,000"; an open-ended zone is "up, above 126,199.63". */
export function headingText(stage: RoadMapStage): string {
  const joined = stage.low === null || stage.high === null ? ', ' : ' to '
  return `${stage.direction}${joined}${zoneText(stage)}`
}

export const arrow = (direction: RoadMapStage['direction']) => (direction === 'up' ? '↑' : '↓')

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

interface Day {
  year: number
  month: number
  day: number
}

function dayOf(date: string): Day {
  const [year, month, day] = date.split('-').map(Number)
  return { year: year!, month: month!, day: day! }
}

const lastDay = ({ year, month }: Day) => new Date(Date.UTC(year, month, 0)).getUTCDate()
const month = (d: Day) => `${MONTHS[d.month - 1]} ${d.year}`
const date = (d: Day) => `${d.day} ${month(d)}`

/** Whole years "2028–2029", whole months "Jan–Mar 2027", else the two days. Null: no window. */
export function windowText(from: string | null, to: string | null): string | null {
  const a = from === null ? null : dayOf(from)
  const b = to === null ? null : dayOf(to)
  const starts = a?.day === 1
  const ends = b !== null && b.day === lastDay(b)
  if (a && b) {
    if (starts && ends) {
      if (a.month === 1 && b.month === 12) {
        return a.year === b.year ? `${a.year}` : `${a.year}–${b.year}`
      }
      if (a.year !== b.year) return `${month(a)}–${month(b)}`
      return a.month === b.month ? month(a) : `${MONTHS[a.month - 1]}–${month(b)}`
    }
    return `${date(a)}–${date(b)}`
  }
  if (a) return `from ${starts ? month(a) : date(a)}`
  if (b) return `until ${ends ? month(b) : date(b)}`
  return null
}

/** How far price is from the zone, as a fraction of price: 0 inside, negative below the price. */
export function zoneDistance(price: number, { low, high }: Zone): number {
  if (low !== null && price < low) return (low - price) / price
  if (high !== null && price > high) return (high - price) / price
  return 0
}

export function distanceText(distance: number): string {
  if (distance === 0) return 'Price is in the zone'
  const percent = (Math.abs(distance) * 100).toFixed(1)
  return `${percent}% ${distance < 0 ? 'below' : 'above'} the price`
}

/** Whether the dates the member typed still fit. `today` is YYYY-MM-DD. */
export function timing(stage: RoadMapStage, today: string): string | null {
  if (stage.entered_at === null) {
    return stage.window_to !== null && stage.window_to < today && stage.done_at === null
      ? 'later than planned'
      : null
  }
  return stage.window_from !== null && stage.entered_at.slice(0, 10) < stage.window_from
    ? 'earlier than planned'
    : null
}

export function activeStage(map: RoadMap): RoadMapStage | undefined {
  return map.active ? map.stages[map.active.number - 1] : undefined
}

export function stateText(map: RoadMap): string {
  if (map.status === 'done') return 'All stages done'
  if (map.status === 'cancelled') return 'Cancelled'
  const active = map.active!
  return `Stage ${active.number} of ${map.stages.length} · ${active.entered ? 'zone reached, not done yet' : 'waiting for price'}`
}

/** "Above 64,603.12 (your level)", "Below 31,000 (stage 1's low)". */
export function cancelText(
  level: CancelLevel,
  side: 'below' | 'above',
  previous: RoadMapStage | undefined,
): string {
  const where = `${side === 'above' ? 'Above' : 'Below'} ${priceText(level.price)}`
  if (level.own || !previous) return `${where} (your level)`
  const end = side === 'above' ? 'high' : 'low'
  const reached = previous.extreme === level.price && previous[end] !== level.price
  return `${where} (stage ${previous.number}'s ${end}${reached ? ' as reached' : ''})`
}

/** "−33.2%". */
export function signedPercent(fraction: number): string {
  const value = fraction * 100
  if (Math.abs(value) < 0.05) return '0.0%'
  return `${value < 0 ? '−' : '+'}${Math.abs(value).toFixed(1)}%`
}
