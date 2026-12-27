import { useId, useState, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import {
  decimalsFor,
  durationWords,
  gapName,
  gapSentence,
  marketLabel,
} from '@/features/gaps/format'
import { DistanceCell, FillCell, StatusLabel } from '@/features/gaps/ledger/parts'
import { PAGE_ROWS } from '@/features/gaps/ledger/GapTable'
import { label } from '@/features/help/terms'
import { formatPrice } from '@/lib/format'
import type { Gap } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'
import { cn } from '@/lib/utils'

interface Props {
  gaps: readonly Gap[]
  selectedId: string | null
  onSelect: (gap: Gap) => void
  instruments: readonly Instrument[]
  /** The answer's time: a card names the year only of another one. */
  asOf: string
}

function Figure({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex grow basis-20 flex-col gap-1">
      <dt className="text-xs text-muted-foreground">{name}</dt>
      <dd className="price whitespace-nowrap">{children}</dd>
    </div>
  )
}

/** The line under the figures: the kind, how long, and the CME price where the card shows spot. */
function sentence(g: Gap, decimals: number, venue: string): string {
  const age = durationWords(g.age_seconds)
  const parts = [gapSentence(g)]
  // A gap whose fill is not computed yet may be filled: it is not called open.
  const open = g.tracked && g.status !== 'filled'
  parts.push(open ? `${label('gap-age')} ${age}.` : `Appeared ${age} ago.`)
  if (g.spot_equivalent) parts.push(`${formatPrice(g.fill_target, decimals)} at the CME.`)
  if (g.kind === 'fvg' && venue) parts.push(`${venue}.`)
  if (!g.tracked) parts.push('How far it is filled is not computed yet.')
  return parts.join(' ')
}

/** The phone's ledger: one card per gap, every figure under its name. */
export function GapCards({ gaps, selectedId, onSelect, instruments, asOf }: Props) {
  const [shown, setShown] = useState(PAGE_ROWS)
  const ids = useId()
  return (
    <>
      <ul className="flex flex-col gap-2">
        {gaps.slice(0, shown).map((g) => {
          const id = String(g.id)
          const selected = id === selectedId
          const decimals = decimalsFor(g.instrument, instruments)
          const { venue } = marketLabel(g.instrument, instruments)
          const spot = g.spot_equivalent
          return (
            <li
              key={id}
              className={cn(
                'relative flex flex-col gap-3 rounded-lg border bg-card p-3 text-sm',
                selected && 'ring-2 ring-ring',
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <button
                  type="button"
                  aria-current={selected ? 'true' : undefined}
                  // Two gaps of one market and day have one name: the rest tells them apart.
                  aria-describedby={`${ids}-${id}-text ${ids}-${id}-figures`}
                  onClick={() => onSelect(g)}
                  className="min-w-0 text-left font-medium outline-none after:absolute after:inset-0 after:rounded-lg focus-visible:after:ring-3 focus-visible:after:ring-ring/50"
                >
                  {gapName(g, instruments, asOf)}
                </button>
                <span className="shrink-0 rounded-md border px-2 py-0.5 text-xs">
                  <StatusLabel gap={g} />
                </span>
              </div>
              <dl id={`${ids}-${id}-figures`} className="flex flex-wrap gap-x-2 gap-y-3">
                {spot ? (
                  <Figure name={`${label('fills-at')}, spot`}>
                    ≈ {formatPrice(spot.fill_target, decimals)}
                  </Figure>
                ) : (
                  <Figure
                    name={
                      g.kind === 'fvg'
                        ? label('fills-at')
                        : `${label('fills-at')}, ${venue || 'CME'}`
                    }
                  >
                    {formatPrice(g.fill_target, decimals)}
                  </Figure>
                )}
                <Figure name={label('away')}>
                  <DistanceCell gap={g} word />
                </Figure>
                <Figure name={label('filled')}>
                  <FillCell gap={g} bar={false} />
                </Figure>
              </dl>
              <p id={`${ids}-${id}-text`} className="text-xs text-muted-foreground">
                {sentence(g, decimals, venue)}
              </p>
            </li>
          )
        })}
      </ul>
      {gaps.length > shown && (
        <div className="flex justify-center p-2">
          <Button variant="outline" size="sm" onClick={() => setShown((n) => n + PAGE_ROWS)}>
            Show {PAGE_ROWS} more
          </Button>
        </div>
      )}
    </>
  )
}
