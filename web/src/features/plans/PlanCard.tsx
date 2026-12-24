import { Clock, Info, TriangleAlert } from 'lucide-react'
import { useId, useState, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { TF_SECONDS } from '@/features/chart/candles'
import { useInstruments } from '@/features/instruments/instruments'
import {
  decimalsOf,
  entryKindLabel,
  expiryText,
  formatQty,
  formatShare,
  formatUsd,
  fromEntry,
  fundingText,
  LIMIT_TEXT,
  liqMultiple,
  nearEdge,
  planTitle,
  priceRange,
  spotLabel,
  warningTitle,
  type PlanAction,
} from '@/features/plans/format'
import { lineView } from '@/features/plans/line'
import {
  CounterTrendBadge,
  PlanStatusBadge,
  PriceWithSpot,
  SideBadge,
} from '@/features/plans/parts'
import { PlanActions, PlanJournal } from '@/features/plans/PlanJournal'
import { PlanMatch } from '@/features/plans/PlanMatch'
import { RiskRuler } from '@/features/plans/RiskRuler'
import { chartInstrumentFor, useShowPlanOnChart } from '@/features/plans/showOnChart'
import { useNow } from '@/features/plans/useNow'
import { CalibratedText } from '@/features/scenarios/Calibrated'
import { likelihoodText, patternName } from '@/features/scenarios/format'
import { formatBasis } from '@/features/scenarios/notation'
import { WaveText } from '@/features/scenarios/WaveText'
import { formatClock, formatPrice } from '@/lib/format'
import { SETUP_NAMES, type Plan } from '@/lib/plans'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

interface Props {
  plan: Plan
  /** `list` on the Plans screen; `panel` in the inspector, side panel and phone sheet. */
  variant: 'list' | 'panel'
  selected?: boolean
  onStatusChange?: (plan: Plan, message: string) => void
  onFormChange?: (plan: Plan, open: boolean) => void
  now?: number
  initialAction?: PlanAction
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </>
  )
}

const Sub = ({ children }: { children: ReactNode }) => (
  <p className="text-xs text-muted-foreground">{children}</p>
)

/** What a moving entry's price is for: the bar it holds for, or the bar it stopped at. */
function LineRows({
  plan,
  format,
  now,
}: {
  plan: Plan
  format: (n: number) => string
  now: number
}) {
  const line = lineView(plan)
  if (!line) return null
  const clock = (at: string | number) => formatClock(new Date(at).toISOString(), new Date(now))
  if (line.moving) {
    const until = Date.parse(line.at) + TF_SECONDS[plan.timeframe] * 1000
    return (
      <>
        <Sub>
          <span className="price">
            Follows the B–D line: this price until {clock(until)}
            {line.next && `, then ${format(line.next.price.perp)}`}
          </span>
        </Sub>
        <Sub>
          <span className="price">
            First {format(line.first.price.perp)} at {clock(line.first.at)}
          </span>
        </Sub>
      </>
    )
  }
  return (
    <Sub>
      {plan.armed_at !== null
        ? `The B–D line at the ${clock(line.at)} bar, which reached it`
        : `The B–D line at the ${clock(line.at)} bar, where it stopped moving`}
    </Sub>
  )
}

/** One trade plan in full (spec: Trade planner › Plan card). Analysis, not advice. */
export function PlanCard({
  plan,
  variant,
  selected,
  onStatusChange,
  onFormChange,
  now,
  initialAction,
}: Props) {
  const clock = useNow()
  const instruments = useInstruments().data
  const instrument = useUi((s) => s.instrument)
  const showOnChart = useShowPlanOnChart()
  const hintsId = useId()
  const [hintsOpen, setHintsOpen] = useState(false)

  const decimals = decimalsOf(plan.instrument, instruments)
  const spotDecimals = decimalsOf(plan.analysis_instrument, instruments)
  const spot = spotLabel(plan.analysis_instrument, instruments)
  const p = (n: number) => formatPrice(n, decimals)
  const ps = (n: number) => formatPrice(n, spotDecimals)
  const range = (zone: readonly number[], format: (n: number) => string) =>
    priceRange(Math.min(...zone), Math.max(...zone), format)
  const price = (pair: { perp: number; spot: number }) => (
    <PriceWithSpot
      perp={pair.perp}
      spot={pair.spot}
      decimals={decimals}
      spotDecimals={spotDecimals}
      label={spot}
    />
  )

  const { scenario, sizing, entry, stop, side } = plan
  const E = entry.price.perp
  const Title = variant === 'list' ? 'h2' : 'h3'
  const grid = 'grid grid-cols-[auto_1fr] content-start gap-x-3 gap-y-1.5 text-sm'

  return (
    <article
      aria-label={planTitle(plan)}
      aria-current={selected ? 'true' : undefined}
      className={cn(
        'flex flex-col gap-3',
        variant === 'list' ? 'rounded-lg border bg-card p-3 text-card-foreground' : 'p-1',
        selected && 'ring-2 ring-ring/60',
      )}
    >
      <header className="flex flex-wrap items-center gap-2">
        <SideBadge side={side} />
        <Title className="text-base font-medium">
          {SETUP_NAMES[plan.setup_type]} · {plan.timeframe}
        </Title>
        <PlanStatusBadge status={plan.status} />
        {plan.counter_trend && <CounterTrendBadge />}
        <span className="price ml-auto text-xs text-muted-foreground">#{plan.id}</span>
      </header>

      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
        <span>
          {patternName(scenario.pattern)} {scenario.direction} · {scenario.degree}
        </span>
        <span aria-hidden>·</span>
        <span>
          <WaveText text={scenario.position} degree={scenario.degree} capital />
        </span>
        <span className="text-xs text-muted-foreground">
          {scenario.rank !== null && `rank ${scenario.rank} · `}
          {likelihoodText(scenario.relative_confidence)} relative likelihood when made
        </span>
        <Button
          variant="ghost"
          size="xs"
          onClick={() => useUi.getState().select({ kind: 'scenario', id: scenario.scenario_id })}
        >
          View count
        </Button>
      </div>

      {scenario.calibrated && ['proposed', 'armed', 'taken'].includes(plan.status) && (
        <p className="text-xs text-muted-foreground">
          <CalibratedText figure={scenario.calibrated} />
        </p>
      )}

      <RiskRuler plan={plan} decimals={decimals} />

      <div className={cn('grid gap-x-6 gap-y-3', variant === 'list' && 'sm:grid-cols-2')}>
        <dl className={grid}>
          <Row label="Entry">
            <p>
              {entryKindLabel(entry.kind)} {price(entry.price)}
            </p>
            {entry.zone && (
              <Sub>
                <span className="price">
                  Zone {range([entry.zone[0].perp, entry.zone[1].perp], p)} (≈{' '}
                  {range([entry.zone[0].spot, entry.zone[1].spot], ps)} {spot})
                </span>
              </Sub>
            )}
            <Sub>
              <WaveText text={entry.rule} degree={scenario.degree} capital />
            </Sub>
            <LineRows plan={plan} format={p} now={now ?? clock} />
          </Row>
          <Row label="Stop">
            <p>{price(stop.price)}</p>
            <Sub>
              <span className="price">{fromEntry(stop.price.perp, E)}</span> from entry
            </Sub>
            <Sub>
              <span className="price">
                Invalidation {p(stop.invalidation.perp)} (≈ {ps(stop.invalidation.spot)} {spot})
              </span>{' '}
              · <WaveText text={stop.rule} degree={scenario.degree} />
            </Sub>
          </Row>
          <Row label="Targets">
            <ul className="flex flex-col gap-1.5">
              {plan.targets.map((t, i) => (
                <li key={i}>
                  <p>
                    <span className="font-medium text-target">T{i + 1}</span>{' '}
                    <span className="price">{range(t.zone, p)}</span>
                    <span className="price text-xs text-muted-foreground">
                      {' · '}
                      {fromEntry(nearEdge(t.zone, side), E)} · {t.reward_to_risk.toFixed(1)}R
                    </span>
                  </p>
                  <Sub>
                    <span className="price">
                      ≈ {range(t.zone_spot, ps)} {spot}
                    </span>
                  </Sub>
                  <Sub>
                    <span aria-hidden>
                      {t.basis.map((b) => formatBasis(b, scenario.degree)).join(', ')}
                    </span>
                    <span className="sr-only">{t.basis.join(', ')}</span>
                  </Sub>
                  {t.confluence.length > 0 && <Sub>Confluence: {t.confluence.join(', ')}</Sub>}
                </li>
              ))}
            </ul>
          </Row>
          <Row label="Reward to risk">
            <span className="price">{plan.reward_to_risk.toFixed(2)}R</span> to T1, net of fees and
            slippage
          </Row>
        </dl>
        <dl className={grid}>
          <Row label="Size">
            <span className="price">
              {formatQty(sizing.qty, plan.instrument)} · {formatUsd(sizing.notional_usd)} notional
            </span>
          </Row>
          <Row label="Leverage">
            <span className="price">
              {Number(sizing.leverage.toFixed(2))}× · margin {formatUsd(sizing.margin_usd)} of{' '}
              {formatUsd(sizing.margin_budget_usd)} budget
            </span>
            , isolated
          </Row>
          <Row label="Liquidation">
            <span className="price text-invalidation">≈ {p(sizing.liquidation_price)}</span>
            <span className="price text-muted-foreground">
              {' '}
              · {fromEntry(sizing.liquidation_price, E)} from entry · {liqMultiple(plan).toFixed(1)}
              × the stop distance
            </span>
            <Sub>Approximate (isolated margin)</Sub>
          </Row>
          <Row label="Risk">
            <span className="price">
              {formatUsd(sizing.risk_usd)} · {formatShare(sizing.risk_pct)} of equity (
              {formatUsd(sizing.equity_usd)})
            </span>
            {sizing.limits.length > 0 && (
              <Sub>
                Requested {formatShare(sizing.requested_risk_pct)}, reduced by{' '}
                {sizing.limits.map((l) => LIMIT_TEXT[l]).join(' and ')}
              </Sub>
            )}
          </Row>
          <Row label="Funding">
            <span className="price">{fundingText(sizing)}</span>
          </Row>
          <Row label="Fees and slippage">
            <span className="price">{formatUsd(sizing.fees_usd)}</span>
            <Sub>At the stop, included in the risk</Sub>
          </Row>
          <Row label="Basis">
            <span className="price">
              Perp − spot {plan.basis >= 0 ? '+' : '−'}
              {Math.abs(plan.basis).toFixed(2)} at {formatClock(plan.basis_at)}
            </span>
          </Row>
        </dl>
      </div>

      {plan.warnings.length > 0 && (
        <ul aria-label="Warnings" className="flex flex-col gap-1.5">
          {plan.warnings.map((w, i) => (
            <li key={i} className="flex gap-2 text-sm">
              <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warning" />
              <p className="min-w-0 break-words">
                <span className="font-medium">{warningTitle(w.code)}.</span> {w.message}
              </p>
            </li>
          ))}
        </ul>
      )}

      <PlanMatch planId={plan.id} />

      <div className="flex flex-col gap-0.5 text-sm">
        <p className="flex items-center gap-1.5">
          <Clock aria-hidden className="size-3.5 text-muted-foreground" />
          {expiryText(plan, now ?? clock)}
        </p>
        <p className="text-xs text-muted-foreground">
          Made at the {formatClock(plan.as_of)} bar close
        </p>
      </div>

      <section className="flex flex-col gap-1">
        <Button
          variant="ghost"
          size="xs"
          className="-ml-2 h-auto self-start whitespace-normal py-1 text-left"
          aria-expanded={hintsOpen}
          aria-controls={hintsId}
          onClick={() => setHintsOpen((v) => !v)}
        >
          Management hints (suggested, not enforced)
        </Button>
        <ul id={hintsId} hidden={!hintsOpen} className="list-disc pl-5 text-sm">
          {plan.hints.map((h) => (
            <li key={h}>{h}</li>
          ))}
        </ul>
      </section>

      <PlanJournal plan={plan} decimals={decimals} initialOpen={variant === 'panel'} />

      <PlanActions
        plan={plan}
        decimals={decimals}
        onStatusChange={onStatusChange}
        onFormChange={onFormChange}
        initialAction={initialAction}
      >
        {chartInstrumentFor(plan, instrument, instruments ?? []) !== null && (
          <Button size="sm" variant="secondary" onClick={() => showOnChart(plan)}>
            Show on chart
          </Button>
        )}
        <Button
          size="sm"
          variant="ghost"
          onClick={() =>
            useUi.getState().explain({ kind: 'plan', id: String(plan.id), title: planTitle(plan) })
          }
        >
          Explain
        </Button>
      </PlanActions>

      <p className="flex gap-1.5 text-xs text-muted-foreground">
        <Info aria-hidden className="mt-px size-3.5 shrink-0" />
        {plan.note}
      </p>
    </article>
  )
}
