import { useState } from 'react'

import { Button } from '@/components/ui/button'
import {
  decimalsFor,
  formatDuration,
  formatGapDate,
  gapTitle,
  marketLabel,
} from '@/features/gaps/format'
import { DistanceCell, FillCell, KindBadge, StatusLabel } from '@/features/gaps/ledger/parts'
import { PAGE_ROWS } from '@/features/gaps/ledger/GapTable'
import { formatPrice } from '@/lib/format'
import type { Gap } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'
import { cn } from '@/lib/utils'

interface Props {
  gaps: readonly Gap[]
  selectedId: string | null
  onSelect: (gap: Gap) => void
  instruments: readonly Instrument[]
}

/** The phone's ledger: one card per gap. */
export function GapCards({ gaps, selectedId, onSelect, instruments }: Props) {
  const [shown, setShown] = useState(PAGE_ROWS)
  return (
    <>
      <ul className="flex flex-col gap-2 p-3">
        {gaps.slice(0, shown).map((g) => {
          const id = String(g.id)
          const selected = id === selectedId
          const decimals = decimalsFor(g.instrument, instruments)
          return (
            <li key={id}>
              <button
                type="button"
                aria-label={gapTitle(g, instruments)}
                aria-current={selected ? 'true' : undefined}
                onClick={() => onSelect(g)}
                className={cn(
                  'flex w-full flex-col gap-1.5 rounded-lg border bg-card p-3 text-left text-sm',
                  selected && 'ring-2 ring-ring',
                )}
              >
                <span className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-2">
                    <span className="font-medium">
                      {marketLabel(g.instrument, instruments).symbol}
                    </span>
                    <KindBadge gap={g} />
                  </span>
                  <StatusLabel gap={g} />
                </span>
                <span className="flex justify-between text-muted-foreground">
                  <span>{formatGapDate(g.formed_at)}</span>
                  <span className="price">{formatDuration(g.age_seconds)}</span>
                </span>
                <span className="price flex flex-wrap items-center justify-between gap-x-3">
                  <span>{formatPrice(g.fill_target, decimals)}</span>
                  {g.spot_equivalent && (
                    <span className="text-muted-foreground">
                      ≈ {formatPrice(g.spot_equivalent.fill_target, decimals)} spot
                    </span>
                  )}
                  <DistanceCell gap={g} />
                  <FillCell gap={g} />
                </span>
              </button>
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
