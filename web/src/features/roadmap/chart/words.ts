/** A road map's stage and distance in one line, for the legend and the phone's Details. Pure. */
import { currentNumber } from '@/features/roadmap/chart/layout'
import { arrow, signedPercent, zoneDistance, zoneText } from '@/features/roadmap/text'
import type { RoadMap } from '@/lib/roadMaps'

export function roadMapWords(map: RoadMap, close: number | null): string {
  const number = currentNumber(map)
  const stage = number === null ? null : map.stages[number - 1]!
  const distance = stage && close !== null ? zoneDistance(close, stage) : null
  const state = map.status === 'cancelled' ? 'cancelled' : map.active?.entered ? 'reached' : null
  return [
    stage
      ? `Stage ${number} of ${map.stages.length} ${arrow(stage.direction)} ${zoneText(stage)}`
      : 'All stages done',
    distance === null ? null : distance === 0 ? 'in the zone' : signedPercent(distance),
    state ?? (map.status === 'active' ? 'waiting' : null),
  ]
    .filter(Boolean)
    .join(' · ')
}
