import { Layers } from 'lucide-react'
import { Link } from 'react-router'

import { CardSkeleton } from '@/components/Skeletons'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { useGap } from '@/features/gaps/api'
import {
  decimalsFor,
  formatDuration,
  formatFillPct,
  formatGapDate,
  formatGapTime,
  gapTitle,
} from '@/features/gaps/format'
import { KindBadge, StatusLabel } from '@/features/gaps/ledger/parts'
import { chartBlocker, useShowGapOnChart } from '@/features/gaps/showOnChart'
import {
  delayText,
  instrumentName,
  useInstruments,
  venueLabel,
} from '@/features/instruments/instruments'
import { formatClock, formatPct, formatPrice } from '@/lib/format'
import type { Gap } from '@/lib/gaps'
import { useUi } from '@/stores/ui'

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="price min-w-0 break-words">{children}</dd>
    </>
  )
}

/** The statistics population a gap belongs to, for the "Fill statistics" link. */
function populationOf(g: Gap): string {
  if (g.kind === 'fvg') return `fvg-${g.tf}`
  if (g.kind === 'maintenance') return g.tier === 'primary' ? 'saturday' : 'daily'
  return 'session'
}

/** A gap in the inspector, the tablet side panel and the phone sheet. */
export function GapDetails({ id }: { id: string }) {
  const lookup = useGap(id)
  const instruments = useInstruments().data ?? []
  const show = useShowGapOnChart()
  const clear = useUi((s) => s.clearSelection)
  const explain = useUi((s) => s.explain)

  if (lookup.status === 'pending') return <CardSkeleton label="gap" />
  if (lookup.status === 'missing') {
    return (
      <EmptyState
        compact
        icon={Layers}
        title="This gap is no longer in the ledger"
        action={
          <Button variant="outline" onClick={clear}>
            Clear selection
          </Button>
        }
      />
    )
  }
  const g = lookup.gap
  if (lookup.status === 'error' || !g) {
    return <ErrorState compact error={lookup.error} onRetry={lookup.retry} />
  }

  const decimals = decimalsFor(g.instrument, instruments)
  const price = (n: number | null) => formatPrice(n, decimals)
  const market = instruments.find((i) => i.key === g.instrument)
  const delay = market ? delayText(market) : null
  const spot = g.spot_equivalent
  const fvg = g.kind === 'fvg'
  const blocker = chartBlocker(g)
  return (
    <article className="flex flex-col gap-3 p-3" aria-label={gapTitle(g, instruments)}>
      <header className="flex flex-col gap-1.5">
        <div className="flex items-center justify-between gap-2">
          <KindBadge gap={g} />
          <StatusLabel gap={g} />
        </div>
        <h3 className="text-sm font-medium">{gapTitle(g, instruments)}</h3>
        <p className="text-xs text-muted-foreground">
          {market ? instrumentName(market) : g.instrument} ·{' '}
          {g.tier === 'primary' ? 'Primary' : 'Minor'}
          {fvg && g.tf ? ` · ${g.tf}` : ''}
        </p>
        {market && delay && market.last_bar_close && (
          <p className="text-xs text-muted-foreground">
            {venueLabel(market.venue)} data arrives {delay} late: fill and distance are as of{' '}
            {formatClock(market.last_bar_close)}.
          </p>
        )}
      </header>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
        <Row label={fvg ? 'Fill target' : 'Fill target (CME level)'}>{price(g.fill_target)}</Row>
        {spot && (
          <Row label="Spot equivalent">
            ≈ {price(spot.fill_target)} (approximate)
            <span className="block text-xs text-muted-foreground">
              basis {spot.basis >= 0 ? '+' : '−'}
              {price(Math.abs(spot.basis))} at {formatClock(spot.basis_at)} ·{' '}
              {spot.spot_instrument.split('@')[0]}
            </span>
          </Row>
        )}
        {g.zone_low !== null && g.zone_high !== null && (
          <Row label="Zone">
            {price(g.zone_low)} – {price(g.zone_high)}
            {g.size_pct !== null && ` (${(g.size_pct * 100).toFixed(2)}%)`}
          </Row>
        )}
        {g.tracked && g.distance_pct !== null && (
          <Row label="Distance from price">
            {formatPct(g.distance_pct * 100)}
            <span className="block text-xs text-muted-foreground">
              target {g.distance_pct > 0 ? 'above' : 'below'} price
            </span>
          </Row>
        )}
        {g.tracked && (
          <Row label="Filled">
            {formatFillPct(g.fill_pct)}
            <span
              role="meter"
              aria-label="Filled"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(g.fill_pct * 100)}
              className="mt-1 block h-1.5 w-full overflow-hidden rounded-full bg-muted"
            >
              <span className="block h-full bg-gap-cme" style={{ width: `${g.fill_pct * 100}%` }} />
            </span>
          </Row>
        )}
        <Row label="Formed">
          {formatGapDate(g.formed_at)} {formatGapTime(g.formed_at)}
          <span className="text-muted-foreground"> ({formatDuration(g.age_seconds)} ago)</span>
        </Row>
        {g.filled_at && (
          <Row label="Filled at">
            {formatGapDate(g.filled_at)} {formatGapTime(g.filled_at)}
          </Row>
        )}
        {g.time_to_fill_seconds !== null && (
          <Row label="Time to fill">{formatDuration(g.time_to_fill_seconds)}</Row>
        )}
        {g.max_excursion !== null && (
          <Row label="Max excursion">
            {price(g.max_excursion)}
            <span className="block text-xs text-muted-foreground">
              furthest move away before filling
            </span>
          </Row>
        )}
        {g.contract_symbol && <Row label="Contract">{g.contract_symbol}</Row>}
        {g.basis_at_formation !== null && (
          <Row label="Basis at formation">{price(g.basis_at_formation)}</Row>
        )}
        {g.notes && <Row label="Notes">{g.notes}</Row>}
      </dl>
      {blocker && (
        <p id={`gap-blocker-${g.id}`} className="text-sm text-muted-foreground">
          {blocker}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          disabled={blocker !== null}
          title={blocker ? `Not drawn on the chart: ${blocker}` : undefined}
          aria-describedby={blocker ? `gap-blocker-${g.id}` : undefined}
          onClick={() => show(g)}
        >
          Show on chart
        </Button>
        <Button
          variant="ghost"
          onClick={() =>
            explain({ kind: 'gap', id: String(g.id), title: gapTitle(g, instruments) })
          }
        >
          Explain
        </Button>
        <Button asChild variant="ghost">
          <Link
            to={`/gaps?tab=stats&market=${encodeURIComponent(g.instrument)}&type=${populationOf(g)}`}
          >
            Fill statistics
          </Link>
        </Button>
      </div>
    </article>
  )
}
