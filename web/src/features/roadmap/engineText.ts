/** The engine's view of a road map in words. Pure. */
import { priceText, zoneText } from '@/features/roadmap/text'
import { likelihoodText } from '@/features/scenarios/format'
import type { EngineCount, TimeframeView } from '@/lib/roadMaps'

const whole = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })
const fine = new Intl.NumberFormat('en-US', { maximumSignificantDigits: 6 })

/** A level worked out from others, without the decimals nobody typed. */
export const levelPrice = (price: number) => (price >= 1000 ? whole : fine).format(price)

export function levelRange({ low, high }: { low: number; high: number }): string {
  return low === high ? levelPrice(low) : `${levelPrice(low)}–${levelPrice(high)}`
}

/** "2 of 5 counts agree · 45% of relative likelihood". */
export function timeframeText(view: TimeframeView): string {
  if (view.counts === 0) return 'No counts stored'
  const counts = view.counts === 1 ? '1 count' : `${view.counts} counts`
  const agree = view.agreeing.length
  if (agree === 0) return `None of ${counts} ${view.counts === 1 ? 'agrees' : 'agree'}`
  const share = likelihoodText(view.agreeing_likelihood)
  return `${agree} of ${counts} ${agree === 1 ? 'agrees' : 'agree'} · ${share} of relative likelihood`
}

function targetText(target: NonNullable<EngineCount['target']>): string {
  const scale = target.log_scale ? ' on a log scale' : ''
  return `${levelRange(target)} (${target.basis.join('; ')}${scale})`
}

/** Why a count agrees or not, with its nearest target. */
export function verdictText(count: EngineCount): string {
  const target = count.target && targetText(count.target)
  switch (count.verdict) {
    case 'agrees':
      return `Target ${target} is in the zone`
    case 'short':
      return `Target ${target} stops short of the zone`
    case 'beyond':
      return `Target ${target} lies past the zone`
    case 'no_target':
      return 'Moves the stage’s way, with no target ahead'
    case 'disagrees':
      return `Disagrees: next move is ${count.next_move}`
  }
}

/** "31,000–33,000", "above 126,199.63". */
export const askedZoneText = (zone: { low: number | null; high: number | null }) =>
  zoneText(zone, priceText)
