import { Layers } from 'lucide-react'
import { Link } from 'react-router'

import { Hint } from '@/components/Hint'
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
  gapName,
  gapSentence,
  gapTitle,
} from '@/features/gaps/format'
import { KindBadge, StatusLabel } from '@/features/gaps/ledger/parts'
import { chartBlocker, useShowGapOnChart } from '@/features/gaps/showOnChart'
import { label, type TermKey } from '@/features/help/terms'
import {
  delayText,
  instrumentName,
  useInstruments,
  venueLabel,
} from '@/features/instruments/instruments'
import { formatClock, formatPct, formatPrice } from '@/lib/format'
import type { Gap } from '@/lib/gaps'
import { useUi } from '@/stores/ui'

function Row({
  name,
  term,
  children,
}: {
  name: string
  term?: TermKey
  children: React.ReactNode
}) {
  return (
    <>
      <dt className="text-muted-foreground">
        {term ? (
          <Hint term={term} name={name}>
            {name}
          </Hint>
        ) : (
          name
        )}
      </dt>
      <dd className="price min-w-0 break-words">{children}</dd>
    </>
  )
}

/** What a distance in price is counted in: index futures move in points. */
function distanceUnit(instrument: string): string {
  const symbol = instrument.split('@')[0] ?? ''
  if (symbol === 'ES' || symbol === 'NQ') return 'points'
  return symbol.endsWith('USDT') ? 'USDT' : 'USD'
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
    <article className="flex flex-col gap-3 p-4" aria-label={gapTitle(g, instruments)}>
      <header className="flex flex-col gap-1.5">
        <div className="flex items-center justify-between gap-2">
          <KindBadge gap={g} />
          <StatusLabel gap={g} />
        </div>
        <h3 className="text-sm font-medium">{gapName(g, instruments)}</h3>
        <p className="text-xs text-muted-foreground">{gapSentence(g)}</p>
        <p className="text-xs text-muted-foreground">
          {market ? instrumentName(market) : g.instrument}
          {(!fvg || g.tf) && ' · '}
          {/* Fair value gaps have no tiers to tell apart. */}
          {fvg
            ? g.tf && `${g.tf} candles`
            : g.tier === 'primary'
              ? 'Primary gap'
              : label('minor-gap')}
        </p>
        {market && delay && market.last_bar_close && (
          <p className="text-xs text-muted-foreground">
            {venueLabel(market.venue)} data arrives {delay} late: “{label('filled')}” and “
            {label('away')}” are as of {formatClock(market.last_bar_close)}.
          </p>
        )}
      </header>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
        <Row name={fvg ? label('fills-at') : `${label('fills-at')}, CME`} term="fills-at">
          {price(g.fill_target)}
        </Row>
        {spot && (
          <Row name={`${label('fills-at')}, spot`} term="approx">
            ≈ {price(spot.fill_target)} (approximate)
            <span className="block font-sans text-xs text-muted-foreground">
              CME price minus spot price ({spot.spot_instrument.split('@')[0]}):{' '}
              {spot.basis >= 0 ? '+' : '−'}
              {price(Math.abs(spot.basis))} at {formatClock(spot.basis_at)}
            </span>
          </Row>
        )}
        {g.zone_low !== null && g.zone_high !== null && (
          <Row name={fvg ? 'Gap from and to' : 'Gap from and to, CME'}>
            {price(g.zone_low)} – {price(g.zone_high)}
            {g.size_pct !== null && ` (${(g.size_pct * 100).toFixed(2)}%)`}
          </Row>
        )}
        {g.tracked && g.distance_pct !== null && (
          <Row name={label('away')} term="away">
            {/* The sign in words; the digits are formatPct's. */}
            {g.distance_pct === 0
              ? 'at'
              : `${formatPct(Math.abs(g.distance_pct) * 100).replace(/^\+/, '')} ${
                  g.distance_pct > 0 ? 'above' : 'below'
                }`}{' '}
            the {fvg ? '' : 'CME '}price
          </Row>
        )}
        {g.tracked && (
          <Row name={label('filled')} term="filled">
            {formatFillPct(g.fill_pct)}
            <span
              role="meter"
              aria-label={label('filled')}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(g.fill_pct * 100)}
              className="mt-1 block h-1.5 w-full overflow-hidden rounded-full bg-muted"
            >
              <span className="block h-full bg-gap-cme" style={{ width: `${g.fill_pct * 100}%` }} />
            </span>
          </Row>
        )}
        <Row name="Appeared">
          {formatGapDate(g.formed_at)} {formatGapTime(g.formed_at)}
          <span className="text-muted-foreground"> ({formatDuration(g.age_seconds)} ago)</span>
        </Row>
        {g.filled_at && (
          <Row name="Filled on">
            {formatGapDate(g.filled_at)} {formatGapTime(g.filled_at)}
          </Row>
        )}
        {g.time_to_fill_seconds !== null && (
          <Row name="Time to fill">{formatDuration(g.time_to_fill_seconds)}</Row>
        )}
        {g.max_excursion !== null && (
          <Row name={label('furthest-away')} term="furthest-away">
            {/* A distance from the gap's edge, not a price (gaps/fills.py). */}
            {price(g.max_excursion)} {distanceUnit(g.instrument)}
            <span className="block font-sans text-xs text-muted-foreground">
              how far price moved away from the gap{' '}
              {g.status === 'filled' ? 'before it filled' : 'so far'}
            </span>
          </Row>
        )}
        {g.contract_symbol && <Row name="Contract">{g.contract_symbol}</Row>}
        {g.basis_at_formation !== null && (
          <Row name={label('price-difference')} term="price-difference">
            {price(g.basis_at_formation)}
            <span className="block font-sans text-xs text-muted-foreground">
              CME price minus spot price, when the gap appeared
            </span>
          </Row>
        )}
        {g.notes && <Row name="Notes">{g.notes}</Row>}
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
            How often they fill
          </Link>
        </Button>
      </div>
    </article>
  )
}
