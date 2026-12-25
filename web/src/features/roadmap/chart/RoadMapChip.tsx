import { Milestone } from 'lucide-react'
import { useStore } from 'zustand'

import { useChart } from '@/features/chart/overlays/hooks'
import { instrumentName, useInstruments } from '@/features/instruments/instruments'
import { currentNumber } from '@/features/roadmap/chart/layout'
import { useShownRoadMap } from '@/features/roadmap/chart/useShownRoadMap'
import { arrow, signedPercent, zoneDistance, zoneText } from '@/features/roadmap/text'
import type { Instrument } from '@/lib/market'
import type { RoadMap } from '@/lib/roadMaps'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

const shape =
  'price inline-flex min-h-6 max-w-full items-center gap-1 self-start rounded-md border px-2 text-left text-xs'
const pressable =
  'hover:bg-accent/50 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none'

function stageText(map: RoadMap): string {
  const number = currentNumber(map)
  if (number === null) return 'All stages done'
  const stage = map.stages[number - 1]!
  return `Stage ${number} of ${map.stages.length} ${arrow(stage.direction)} ${zoneText(stage)}`
}

function Chip({ map }: { map: RoadMap }) {
  const { chart, store } = useChart()
  const close = useStore(store, (s) => s.latest?.bar.close ?? null)
  const fitted = useUi((s) => s.roadMapFit?.id === map.id)
  const logScale = useUi((s) => s.logScale)
  const number = currentNumber(map)
  const stage = number === null ? null : map.stages[number - 1]!
  const distance = stage && close !== null ? zoneDistance(close, stage) : null
  const state = map.status === 'cancelled' ? 'cancelled' : map.active?.entered ? 'reached' : null
  const text = [
    stageText(map),
    distance === null ? null : distance === 0 ? 'in the zone' : signedPercent(distance),
    state ?? (map.status === 'active' ? 'waiting' : null),
  ]
    .filter(Boolean)
    .join(' · ')

  const back = () => {
    useUi.getState().endRoadMapFit()
    chart.timeScale().resetTimeScale()
  }
  return (
    <div className="flex max-w-full flex-wrap items-center gap-1">
      <button
        type="button"
        aria-label={`Road map ${map.name}: ${text}. Show its details`}
        onClick={() => useUi.getState().select({ kind: 'roadmap', id: String(map.id) })}
        className={cn(shape, pressable)}
      >
        <Milestone aria-hidden className="size-3 shrink-0" />
        {text}
      </button>
      <button
        type="button"
        onClick={() => (fitted ? back() : useUi.getState().fitRoadMap(map.id))}
        className={cn(shape, pressable)}
      >
        {fitted ? 'Back to price' : 'Whole map'}
      </button>
      <button
        type="button"
        aria-pressed={logScale}
        aria-label="Log scale"
        onClick={() => useUi.getState().toggleLogScale()}
        className={cn(shape, pressable, logScale && 'bg-accent')}
      >
        Log
      </button>
    </div>
  )
}

/** The road map in the chart's legend; on another market of the coin, the way to its chart. */
export function RoadMapChip({ instrument }: { instrument: Instrument }) {
  const { map, elsewhere } = useShownRoadMap(instrument.key)
  const instruments = useInstruments().data
  if (map) return <Chip map={map} />
  if (!elsewhere) return null
  const market = instruments?.find((i) => i.key === elsewhere.instrument)
  // A market that is not watched has no chart to go to.
  if (!market) return null
  const number = currentNumber(elsewhere)
  const stage = number === null ? null : elsewhere.stages[number - 1]!
  const what = stage ? `: stage ${number} ${arrow(stage.direction)} ${zoneText(stage)}` : ''
  const text = `Road map on ${instrumentName(market)}${what}`
  return (
    <button
      type="button"
      aria-label={`${text}. Show it on its chart`}
      onClick={() => useUi.getState().setInstrument(market.key)}
      className={cn(shape, pressable)}
    >
      <Milestone aria-hidden className="size-3 shrink-0" />
      {text}
    </button>
  )
}
