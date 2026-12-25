import type { Ref } from 'react'

import { instrumentName, useInstruments } from '@/features/instruments/instruments'
import { RoadMapStatus } from '@/features/roadmap/RoadMapStatus'
import { stateText } from '@/features/roadmap/text'
import type { RoadMap } from '@/lib/roadMaps'

export function RoadMapCard({ map, ref }: { map: RoadMap; ref?: Ref<HTMLElement> }) {
  const instrument = useInstruments().data?.find((i) => i.key === map.instrument)
  const heading = `road-map-${map.id}`
  return (
    <article
      ref={ref}
      tabIndex={-1}
      aria-labelledby={heading}
      className="flex flex-col gap-3 rounded-lg border bg-card p-4 outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <header>
        <h2 id={heading} className="font-semibold break-words">
          {map.name}
        </h2>
        <p className="text-sm text-muted-foreground">
          {instrument ? instrumentName(instrument) : map.instrument} · {stateText(map)}
        </p>
      </header>
      <RoadMapStatus map={map} />
    </article>
  )
}
