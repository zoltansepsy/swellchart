import { Fact, FactGrid } from '@/components/Fact'
import { invalidLabel, label, targetLabel } from '@/features/help/terms'
import { hasLevel, levelText, pctFrom } from '@/features/scenarios/format'
import {
  allReachedNote,
  areaText,
  awayRangeText,
  awayText,
  invalidSide,
  passedWarning,
  targetReached,
  type LastClose,
} from '@/features/scenarios/plain'
import type { Scenario, TargetZone } from '@/lib/contract'
import { formatPrice } from '@/lib/format'

interface CountFactsProps {
  scenario: Scenario
  /** Distances are measured from it; hidden while it is null. */
  lastClose: LastClose | null
  decimals: number
  /** In a replay nothing is judged: the count's waves are today's. */
  replay?: boolean
  /** Decimals of the distances in percent. */
  pctDecimals: number
  /** The first of the count's targets that are shown here. */
  targets: readonly TargetZone[]
  /** To the nearer edge of a target area (the list), or to both edges. */
  edges: 'near' | 'both'
}

/** The invalid level and the targets of a count, each with its name and distance. */
export function CountFacts({
  scenario: s,
  lastClose,
  decimals,
  pctDecimals,
  targets,
  edges,
  replay = false,
}: CountFactsProps) {
  const price = s.invalidation.price
  const p = (n: number) => formatPrice(n, decimals)
  const close = lastClose?.price ?? null
  const pct = (n: number) => pctFrom(n, close!)
  const allReached = replay ? null : allReachedNote(s, decimals, lastClose)
  return (
    <div className="flex flex-col gap-1">
      {/* The hints stay pressable on a card that is one big button. */}
      <FactGrid className="flex flex-wrap gap-x-6 [&_[data-hint]]:z-10">
        <Fact
          term="invalid"
          label={invalidLabel(invalidSide(s))}
          value={levelText(price, decimals)}
          tone="invalidation"
          warning={passedWarning(s, lastClose)}
          note={close !== null && hasLevel(price) ? awayText(pct(price), pctDecimals) : undefined}
        />
        {targets.map((t, i) => {
          const low = Math.min(...t.zone)
          const high = Math.max(...t.zone)
          const reached = !replay && targetReached(s, t.zone, lastClose)
          let note: string | undefined = reached ? label('target-passed') : undefined
          if (close !== null) {
            const near = close < low ? low : close > high ? high : close
            note =
              near === close
                ? 'the last close is in this area'
                : edges === 'near'
                  ? awayText(pct(near), pctDecimals)
                  : awayRangeText(pct(low), pct(high), pctDecimals)
            if (reached) note = `${label('target-passed')}: ${note}`
          }
          return (
            <Fact
              key={i}
              term="target"
              label={targetLabel(i + 1)}
              value={areaText(t.zone, p)}
              tone="target"
              note={note}
            />
          )
        })}
      </FactGrid>
      {allReached && <p className="text-sm">{allReached}</p>}
      {targets.length === 0 && <p className="text-sm text-muted-foreground">No targets</p>}
    </div>
  )
}
