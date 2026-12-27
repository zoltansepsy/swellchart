import { Clock, Info } from 'lucide-react'
import { memo, type ReactNode } from 'react'

import { Fact, FactGrid } from '@/components/Fact'
import { Fold } from '@/components/Fold'
import { Hint } from '@/components/Hint'
import { Said } from '@/components/Said'
import { Button } from '@/components/ui/button'
import { useAccount } from '@/features/account/queries'
import { TF_SECONDS } from '@/features/chart/candles'
import { invalidLabel, label, targetLabel } from '@/features/help/terms'
import { useInstruments } from '@/features/instruments/instruments'
import {
  CANDLE_LENGTHS,
  coinsOf,
  decimalsOf,
  distanceFromEntry,
  expiryText,
  formatQty,
  formatShare,
  formatUsd,
  fundingText,
  LIMIT_TEXT,
  liqMultiple,
  nearEdge,
  planTitle,
  priceRange,
  spotLabel,
} from '@/features/plans/format'
import { notEnded } from '@/features/plans/filters'
import { lineView } from '@/features/plans/line'
import { PlanStatusBadge, SideBadge } from '@/features/plans/parts'
import { PlanActions, PlanJournal } from '@/features/plans/PlanJournal'
import { PlanMatch } from '@/features/plans/PlanMatch'
import { PlanPosition } from '@/features/plans/PlanPosition'
import { PlanWarnings } from '@/features/plans/PlanWarnings'
import { RiskRuler } from '@/features/plans/RiskRuler'
import { chartInstrumentFor, useShowPlanOnChart } from '@/features/plans/showOnChart'
import { useNow } from '@/features/plans/useNow'
import { CalibratedText } from '@/features/scenarios/Calibrated'
import { likelihoodText, patternName } from '@/features/scenarios/format'
import { formatBasis } from '@/features/scenarios/notation'
import { WaveText } from '@/features/scenarios/WaveText'
import { PlanSizeHint } from '@/features/trend/PlanSizeHint'
import { formatClock, formatPrice } from '@/lib/format'
import { SETUP_NAMES, type Plan, type PlanTarget } from '@/lib/plans'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

interface Props {
  plan: Plan
  /** `list` on the Plans screen; `panel` in the inspector, side panel and phone sheet. */
  variant: 'list' | 'panel'
  selected?: boolean
  onStatusChange?: (plan: Plan, message: string) => void
  onFormChange?: (plan: Plan, open: boolean, endedHere: boolean) => void
  now?: number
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
      <div className="flex flex-col gap-0.5">
        <Sub>
          <span className="price">
            The entry follows the B–D line: this price until {clock(until)}
            {line.next && `, then ${format(line.next.price.perp)}`}
          </span>
        </Sub>
        <Sub>
          <span className="price">
            First {format(line.first.price.perp)} at {clock(line.first.at)}
          </span>
        </Sub>
      </div>
    )
  }
  return (
    <Sub>
      {plan.armed_at !== null
        ? `The entry is the B–D line at the ${clock(line.at)} bar, which reached it`
        : `The entry is the B–D line at the ${clock(line.at)} bar, where it stopped moving`}
    </Sub>
  )
}

/** Why a target is where it is, and what else points there. */
function TargetWhy({ target, degree }: { target: PlanTarget; degree: Plan['scenario']['degree'] }) {
  return (
    <>
      <Sub>
        {label('target-basis')}:{' '}
        <span aria-hidden>{target.basis.map((b) => formatBasis(b, degree)).join(', ')}</span>
        <span className="sr-only">{target.basis.join(', ')}</span>
      </Sub>
      {target.confluence.length > 0 && <Sub>Confluence: {target.confluence.join(', ')}</Sub>}
    </>
  )
}

/** A named line of a fold: the name, then the figures. */
function Line({ name, children, tone }: { name: ReactNode; children: ReactNode; tone?: string }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className={cn('text-xs text-muted-foreground', tone)}>{name}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  )
}

/** A converted price: its name at the left, the price at the right. */
function SpotLine({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-3">
      <dt className="text-xs text-muted-foreground">{name}</dt>
      <dd className="price min-w-0 text-right break-words">{children}</dd>
    </div>
  )
}

function Card({ plan, variant, selected, onStatusChange, onFormChange, now }: Props) {
  const clock = useNow()
  const instruments = useInstruments().data
  const instrument = useUi((s) => s.instrument)
  const margin = useAccount().data?.connection?.margin_mode
  const showOnChart = useShowPlanOnChart()

  const decimals = decimalsOf(plan.instrument, instruments)
  const spotDecimals = decimalsOf(plan.analysis_instrument, instruments)
  const spot = spotLabel(plan.analysis_instrument, instruments)
  const p = (n: number) => formatPrice(n, decimals)
  const ps = (n: number) => formatPrice(n, spotDecimals)
  const range = (zone: readonly number[], format: (n: number) => string, join?: string) =>
    priceRange(Math.min(...zone), Math.max(...zone), format, join)

  const { scenario, sizing, entry, stop, side, targets } = plan
  const E = entry.price.perp
  const distance = (n: number) => distanceFromEntry(n, E)
  const Title = variant === 'list' ? 'h2' : 'h3'
  const Sub2 = variant === 'list' ? 'h3' : 'h4'
  const { base, quote } = coinsOf(plan.instrument)
  // Beside the member's own figures, the plan's say that they are the plan's.
  const held = plan.status === 'taken' && !!plan.position
  const planFigure = (name: string) => (held ? `Plan ${name.toLowerCase()}` : name)
  const first = targets[0]
  const later = targets.slice(1)
  // Named as it is: a portfolio-margin account is not told that it uses cross margin.
  const otherMargin =
    margin === 'cross' || margin === 'portfolio'
      ? `${margin} margin`
      : plan.warnings.some((w) => w.code === 'account_not_isolated')
        ? 'not isolated margin'
        : null
  const moving = lineView(plan)?.moving
  const lower = plan.basis > 0 ? 'lower' : 'higher'
  const signedBasis = `${plan.basis >= 0 ? '+' : '−'}${Math.abs(plan.basis).toFixed(2)}`

  return (
    <article
      aria-label={planTitle(plan)}
      aria-current={selected ? 'true' : undefined}
      className={cn(
        'flex flex-col gap-3',
        variant === 'list' ? 'rounded-lg border bg-card p-4 text-card-foreground' : 'p-1',
        selected && 'ring-2 ring-ring/60',
      )}
    >
      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <SideBadge side={side} />
          <Title className="text-base font-medium">
            {plan.instrument.split('@')[0]}
            {plan.instrument.endsWith('-perp') && ' perpetual'}
          </Title>
          <span className="price ml-auto text-xs text-muted-foreground">Plan {plan.id}</span>
        </div>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
          <span className="inline-flex items-center gap-1">
            <PlanStatusBadge status={plan.status} />
            <Hint term="plan-status" name={label('plan-status')} bare />
          </span>
          <span>
            {SETUP_NAMES[plan.setup_type]}, {CANDLE_LENGTHS[plan.timeframe]} candles, made{' '}
            {formatClock(plan.as_of)}
          </span>
        </div>
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Clock aria-hidden className="size-3.5 shrink-0" />
          {expiryText(plan, now ?? clock)}
        </p>
      </header>

      <PlanWarnings plan={plan} />

      <PlanMatch planId={plan.id} />

      <PlanPosition plan={plan} decimals={decimals} />

      <section className="flex flex-col gap-3">
        <div className="flex items-center gap-1.5">
          <Sub2 className="text-sm font-medium">The plan</Sub2>
          <Hint term="ruler" name={label('ruler')} bare />
        </div>
        <RiskRuler plan={plan} decimals={decimals} />
        <Sub>
          Prices in {quote} per {base}, on the perpetual.
        </Sub>
        <FactGrid className={variant === 'panel' ? 'sm:grid-cols-2' : undefined}>
          <Fact
            term="entry"
            label={`${planFigure(label('entry'))}, ${entry.kind === 'limit' ? 'limit' : 'stop'} order`}
            value={p(E)}
            note={
              entry.zone
                ? `zone ${range([entry.zone[0].perp, entry.zone[1].perp], p, ' to ')}`
                : moving
                  ? 'moves every bar'
                  : undefined
            }
          />
          <Fact
            term="stop"
            label={planFigure(label('stop'))}
            tone="invalidation"
            value={p(stop.price.perp)}
            note={distance(stop.price.perp)}
          />
          <Fact
            term="target"
            label={planFigure(targetLabel(1))}
            tone="target"
            value={first ? p(nearEdge(first.zone, side)) : 'None'}
            note={
              first &&
              `${distance(nearEdge(first.zone, side))}${
                first.zone[0] === first.zone[1] ? '' : `, zone ${range(first.zone, p, ' to ')}`
              }`
            }
          />
          <Fact
            term="reward-to-risk"
            label={planFigure(label('reward-to-risk'))}
            value={`${plan.reward_to_risk.toFixed(2)} to 1`}
            note="to target 1, after fees and slippage"
          />
          <Fact
            term="planned-risk"
            value={formatUsd(sizing.risk_usd)}
            note={
              <>
                {formatShare(sizing.risk_pct)} of your {formatUsd(sizing.equity_usd)}
                {sizing.limits.length > 0 &&
                  `. Requested ${formatShare(sizing.requested_risk_pct)}, reduced by ${sizing.limits
                    .map((l) => LIMIT_TEXT[l])
                    .join(' and ')}`}
              </>
            }
          />
          <Fact
            term="size"
            label={planFigure(label('size'))}
            value={formatQty(sizing.qty, plan.instrument)}
            note={
              <>
                worth {formatUsd(sizing.notional_usd)}
                <PlanSizeHint plan={plan} />
              </>
            }
          />
          <Fact
            term="liquidation"
            label={planFigure(label('liquidation'))}
            tone="invalidation"
            value={`≈ ${p(sizing.liquidation_price)}`}
            note={`${distance(sizing.liquidation_price)}, ${liqMultiple(plan).toFixed(1)} times as far as the stop. An estimate that ${
              otherMargin
                ? `does not hold for your account: ${otherMargin}`
                : 'assumes isolated margin'
            }`}
          />
          <Fact
            term="leverage"
            label={planFigure(label('leverage'))}
            value={`${Number(sizing.leverage.toFixed(2))}×`}
            note={`${formatUsd(sizing.margin_usd)} margin of ${formatUsd(sizing.margin_budget_usd)} budget, ${otherMargin ? 'figured for isolated margin' : 'isolated'}`}
          />
        </FactGrid>
        <LineRows plan={plan} format={p} now={now ?? clock} />
      </section>

      <div>
        {later.length > 0 && (
          <Fold
            id="plan-targets"
            title={planFigure(later.length === 1 ? targetLabel(2) : 'Targets 2 and 3')}
            summary={
              <span className="price">
                {later.map((t) => p(nearEdge(t.zone, side))).join(' and ')}
              </span>
            }
            term="target"
            pro="open"
          >
            <dl className="flex flex-col gap-2 text-sm">
              {later.map((t, i) => (
                <Line key={i} name={planFigure(targetLabel(i + 2))} tone="text-target">
                  <p className="price">{range(t.zone, p)}</p>
                  <Sub>
                    {distance(nearEdge(t.zone, side))}, {t.reward_to_risk.toFixed(1)} times the risk
                  </Sub>
                  <TargetWhy target={t} degree={scenario.degree} />
                </Line>
              ))}
            </dl>
          </Fold>
        )}
        <Fold
          id="plan-spot"
          title={`The same prices on ${spot}`}
          summary={
            plan.basis === 0 ? (
              'the same'
            ) : (
              <span className="price">
                about {Math.abs(plan.basis).toFixed(2)} {lower}
              </span>
            )
          }
          term="price-difference"
          pro="open"
        >
          <dl className="flex flex-col gap-1 text-sm">
            <SpotLine name="≈ Plan entry">
              <Said>{`≈ ${ps(entry.price.spot)}`}</Said>
            </SpotLine>
            {entry.zone && (
              <SpotLine name={`≈ ${planFigure('Entry zone')}`}>
                <Said>{`≈ ${range([entry.zone[0].spot, entry.zone[1].spot], ps)}`}</Said>
              </SpotLine>
            )}
            <SpotLine name="≈ Plan stop">
              <Said>{`≈ ${ps(stop.price.spot)}`}</Said>
            </SpotLine>
            <SpotLine name={`≈ ${invalidLabel(side === 'long' ? 'below' : 'above')}`}>
              <Said>{`≈ ${ps(stop.invalidation.spot)}`}</Said>
            </SpotLine>
            {targets.map((t, i) => (
              <SpotLine key={i} name={`≈ Plan target ${i + 1}`}>
                <Said>{`≈ ${range(t.zone_spot, ps)}`}</Said>
              </SpotLine>
            ))}
            <SpotLine name={`Price difference, perpetual minus ${spot}`}>
              {signedBasis} {quote} at {formatClock(plan.basis_at)}
            </SpotLine>
          </dl>
        </Fold>
        <Fold
          id="plan-costs"
          title="Fees and funding"
          summary={<span className="price">{formatUsd(sizing.fees_usd)} fees</span>}
          term="fees"
          pro="open"
        >
          <dl className="flex flex-col gap-2 text-sm">
            <Line name={label('fees')}>
              <p className="price">{formatUsd(sizing.fees_usd)}</p>
              <Sub>At the stop, included in the planned risk</Sub>
            </Line>
            <Line name={label('funding')}>
              <p className="price">
                <Said>{fundingText(sizing)}</Said>
              </p>
            </Line>
          </dl>
        </Fold>
        <Fold id="plan-why" title="Why this entry and stop" pro="open">
          <div className="flex flex-col gap-2 text-sm">
            <p>
              {patternName(scenario.pattern)} {scenario.direction}, {scenario.degree}.{' '}
              <WaveText text={scenario.position} degree={scenario.degree} capital />.
            </p>
            <Sub>
              When the plan was made, its count
              {scenario.rank !== null && ` was number ${scenario.rank} in the ranking and`} had a{' '}
              {likelihoodText(scenario.relative_confidence)} share of it. The counts of one candle
              length share 100% (up to 20 of them): a ranking, not a probability.
            </Sub>
            {scenario.calibrated && notEnded(plan.status) && (
              <Sub>
                <CalibratedText figure={scenario.calibrated} />
              </Sub>
            )}
            <dl className="flex flex-col gap-2">
              <Line name={planFigure(label('entry'))}>
                <WaveText text={entry.rule} degree={scenario.degree} capital />
              </Line>
              <Line name={planFigure(label('stop'))}>
                <p className="price">
                  {invalidLabel(side === 'long' ? 'below' : 'above')} {p(stop.invalidation.perp)}
                </p>
                <Sub>
                  <WaveText text={stop.rule} degree={scenario.degree} capital />
                </Sub>
              </Line>
              {first && (
                <Line name={planFigure(targetLabel(1))}>
                  <Sub>{first.reward_to_risk.toFixed(1)} times the risk</Sub>
                  <TargetWhy target={first} degree={scenario.degree} />
                </Line>
              )}
            </dl>
            <Button
              variant="outline"
              size="sm"
              className="self-start"
              onClick={() =>
                useUi.getState().select({ kind: 'scenario', id: scenario.scenario_id })
              }
            >
              View count
            </Button>
          </div>
        </Fold>
        <Fold id="plan-manage" title="How to manage it" summary="suggestions" pro="closed">
          <p className="text-xs text-muted-foreground">Suggested, not enforced.</p>
          <ul className="list-disc pl-5 text-sm">
            {plan.hints.map((h) => (
              <li key={h}>{h}</li>
            ))}
          </ul>
        </Fold>
      </div>

      <PlanJournal plan={plan} decimals={decimals} initialOpen={variant === 'panel'} />

      <PlanActions
        plan={plan}
        decimals={decimals}
        onStatusChange={onStatusChange}
        onFormChange={onFormChange}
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

/**
 * One trade plan in full (spec: Trade planner › Plan card). Warnings first, then the member's own
 * position, the ruler, eight figures and the folds. Analysis, not advice.
 */
export const PlanCard = memo(Card)
