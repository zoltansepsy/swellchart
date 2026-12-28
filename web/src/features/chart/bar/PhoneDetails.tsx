/** Everything the rows leave out, in a sheet. */
import { useId, useState, type ReactNode } from 'react'
import { useStore } from 'zustand'

import { BottomSheet } from '@/components/BottomSheet'
import { Fact, FactGrid } from '@/components/Fact'
import { Button } from '@/components/ui/button'
import { sizeText, stampText } from '@/features/account/text'
import { groupExits } from '@/features/account/chart/drawing'
import { signedText } from '@/features/account/format'
import { useAccount, usePositions, type ChartPosition } from '@/features/account/queries'
import { invalidLevel, rankedName, targets } from '@/features/chart/bar/levels'
import { riskOld, type Risk } from '@/features/chart/bar/position'
import type { Warning } from '@/features/chart/bar/warnings'
import { useChart, useRegistry } from '@/features/chart/overlays/hooks'
import { label } from '@/features/help/terms'
import { decimalsFor } from '@/features/gaps/format'
import { instrumentName, useInstruments } from '@/features/instruments/instruments'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { atRisk } from '@/features/plans/positionRisk'
import type { ShownRoadMap } from '@/features/roadmap/chart/useShownRoadMap'
import { roadMapWords } from '@/features/roadmap/chart/words'
import { likelihoodText } from '@/features/scenarios/format'
import { countPhrase } from '@/features/scenarios/plain'
import { RankBadge } from '@/features/scenarios/RankBadge'
import { countStart, useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { useWaveSupport } from '@/features/scenarios/waveSupport'
import type { MarginMode } from '@/lib/account'
import type { Scenario } from '@/lib/contract'
import { formatPct, formatPrice, formatVolume } from '@/lib/format'
import { useUi, type ChartPane } from '@/stores/ui'

const PANES: [ChartPane, 'volume' | 'rsi' | 'macd'][] = [
  ['volume', 'volume'],
  ['rsi', 'rsi'],
  ['macd', 'macd'],
]

/** Where the sheet opens: at its top, or at the count. */
export type DetailsAt = 'top' | 'count'

export interface PhoneDetailsProps {
  /** null: closed. */
  at: DetailsAt | null
  onClose: () => void
  instrument: string
  warnings: readonly Warning[]
  notes: readonly Warning[]
  /** "Next move: 15m down, 1h up", or null. */
  nextMoves: string | null
  /** The positions of this market. */
  positions: readonly ChartPosition[]
  risk: (p: ChartPosition) => Risk
  riskFailed: boolean
  /** Positions on other markets of the coin. */
  elsewhere: readonly ChartPosition[]
  /** null in replay. */
  road: ShownRoadMap | null
  chosen: Scenario | null
  others: readonly Scenario[]
  /** The count's targets that are reached, and whether the last close passed its invalid level. */
  reached: ReadonlySet<number>
  passed: boolean
  nextRelease: string | null
  replay: boolean
}

/** Each position of this market in full: the only place for them on a turned phone. */
function OwnPositions({
  positions,
  risk,
  riskFailed,
}: {
  positions: readonly ChartPosition[]
  risk: (p: ChartPosition) => Risk
  riskFailed: boolean
}) {
  const { decimals } = useChart()
  const full = usePositions().data?.positions
  const margin: MarginMode | null | undefined = useAccount().data?.connection?.margin_mode
  const price = (v: number) => formatPrice(v, decimals)
  return positions.map((own) => {
    const p = full?.find((x) => x.symbol === own.symbol && x.position_idx === own.position_idx)
    if (!p) return null
    const found = risk(own)
    const lose =
      typeof found === 'object'
        ? atRisk({ ...p, risk_usd: found.risk_usd, risk_basis: found.basis }, null, margin)
        : null
    // As the row: orders at one price are one stop.
    const stops = groupExits(own, 'stop', decimals)
    const about = margin === 'cross' || margin === 'portfolio' ? '≈ ' : ''
    return (
      <section key={`${p.symbol}:${p.position_idx}`} className="flex flex-col gap-2">
        <h3 className="font-medium">
          Your position: {p.side} {sizeText(p.qty, p.symbol)}
        </h3>
        <FactGrid>
          <Fact term="your-entry" value={price(p.entry_price)} />
          <Fact term="your-size" value={sizeText(p.qty, p.symbol)} />
          {/* A plain pair: the glossary has no word for it, the account screen neither. */}
          <div className="flex min-w-0 flex-col gap-0.5">
            <dt className="text-xs text-muted-foreground">Unrealised result</dt>
            <dd className="price text-base break-words">
              {p.unrealised_pnl === null
                ? 'Not known'
                : signedText(p.unrealised_pnl, p.settle_coin)}
            </dd>
            <dd className="text-xs text-muted-foreground">read {stampText(p.read_at)}</dd>
          </div>
          <Fact
            term="your-stop"
            value={
              stops.length > 0
                ? stops.map((e) => price(e.price)).join(', ')
                : p.trailing_stop !== null
                  ? 'Trailing stop'
                  : 'No stop'
            }
            note={
              stops.length > 0 && !p.stop_covers_all
                ? 'for part of the position'
                : p.trailing_stop !== null
                  ? `trailing stop ${price(p.trailing_stop)} from the best price`
                  : undefined
            }
          />
          {lose && (
            <Fact
              term="at-risk"
              value={lose.value}
              note={riskOld(own, found, riskFailed) ? `old figure, ${lose.note}` : lose.note}
            />
          )}
          <Fact
            term="your-liquidation"
            value={p.liq_price === null ? 'Not given by Bybit' : `${about}${price(p.liq_price)}`}
          />
        </FactGrid>
      </section>
    )
  })
}

const link =
  'min-h-10 text-left underline underline-offset-4 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none'

/** A position or a road map on another market of the coin, with the way to its chart. */
function Elsewhere({
  positions,
  road,
  onClose,
}: {
  positions: readonly ChartPosition[]
  road: ShownRoadMap | null
  onClose: () => void
}) {
  const instruments = useInstruments().data
  const go = (key: string, text: ReactNode) => {
    // A market that is not watched has no chart to go to.
    if (!instruments?.some((i) => i.key === key)) return <p key={key}>{text}</p>
    return (
      <button
        key={key}
        type="button"
        className={link}
        onClick={() => {
          useUi.getState().setInstrument(key)
          onClose()
        }}
      >
        {text}
      </button>
    )
  }
  const map = road?.elsewhere
  const market = map && instruments?.find((i) => i.key === map.instrument)
  return (
    <div className="flex flex-col empty:hidden">
      {positions.map((p) => (
        <div key={`${p.symbol}:${p.position_idx}`} className="contents">
          {go(
            p.instrument,
            `Bybit perpetual: ${p.side} ${sizeText(p.qty, p.symbol)} at ${formatPrice(p.entry_price, decimalsFor(p.instrument, instruments ?? []))}`,
          )}
        </div>
      ))}
      {map && market && go(market.key, `Road map on ${instrumentName(market)}`)}
    </div>
  )
}

/** The road map of this market: its stage, how far that is, and the way to see all of it. */
function RoadMapPart({ road, onClose }: { road: ShownRoadMap | null; onClose: () => void }) {
  const { chart, store } = useChart()
  const close = useStore(store, (s) => s.latest?.bar.close ?? null)
  const fit = useUi((s) => s.roadMapFit?.id)
  const map = road?.map
  if (!map) return null
  const fitted = fit === map.id
  return (
    <section className="flex flex-col items-start gap-2">
      <h3 className="font-medium">Road map: {map.name}</h3>
      <p className="price">{roadMapWords(map, close)}</p>
      <Button
        variant="outline"
        className="h-10"
        onClick={() => {
          if (fitted) {
            useUi.getState().endRoadMapFit()
            chart.timeScale().resetTimeScale()
          } else useUi.getState().fitRoadMap(map.id)
          onClose()
        }}
      >
        {fitted ? 'Back to price' : 'Whole map'}
      </Button>
    </section>
  )
}

export function PhoneDetails(props: PhoneDetailsProps) {
  const { at, onClose } = props
  return (
    <BottomSheet
      open={at !== null}
      onOpenChange={(open) => !open && onClose()}
      title="Details"
      snapPoints={[0.6, 0.92]}
      initialSnap={at === 'count' ? 1 : 0}
    >
      {/* Mounted while open: only it follows the price. */}
      <Body {...props} />
    </BottomSheet>
  )
}

function Body({
  at,
  onClose,
  instrument,
  warnings,
  notes,
  nextMoves,
  positions,
  risk,
  riskFailed,
  elsewhere,
  road,
  chosen,
  others,
  reached,
  passed,
  nextRelease,
  replay,
}: PhoneDetailsProps) {
  const { store, decimals, readoutSlots } = useChart()
  const latest = useStore(store, (s) => s.latest)
  const panes = useUi((s) => s.panes)
  const gaps = useRegistry(readoutSlots)
  const countId = useId()
  const { bitcoinOnly } = useWaveSupport(instrument)
  // Once per opening: the count is brought to the top of the sheet's body as its section appears.
  // By the body's own scroll: `scrollIntoView` would move the page while the sheet slides in.
  const [countAt] = useState(() => (el: HTMLElement | null) => {
    const body = el?.parentElement?.parentElement
    if (el && body)
      body.scrollTop += el.getBoundingClientRect().top - body.getBoundingClientRect().top
  })
  const price = (v: number) => formatPrice(v, decimals)
  const close = latest?.bar.close ?? null
  const invalid = chosen ? invalidLevel(chosen, close, decimals, passed) : null
  const targetList = chosen ? targets(chosen, reached, close, decimals) : []
  const gap =
    close === null
      ? null
      : ([...gaps.values()].find((e) => e.slot === 'gap')?.provider(close) ?? null)

  return (
    <div className="flex flex-col gap-4 px-4 pb-6 text-sm">
      {(warnings.length > 0 || notes.length > 0 || nextMoves) && (
        <ul className="flex flex-col gap-2">
          {[...warnings, ...notes].map((w, i) => (
            <li key={w.text}>
              <span className={i < warnings.length ? 'block text-warning' : 'block'}>{w.text}</span>
              {w.detail && <span className="block text-muted-foreground">{w.detail}</span>}
            </li>
          ))}
          {nextMoves && <li className="text-muted-foreground">{nextMoves}</li>}
        </ul>
      )}

      {positions.length > 0 && (
        <OwnPositions positions={positions} risk={risk} riskFailed={riskFailed} />
      )}
      <Elsewhere positions={elsewhere} road={road} onClose={onClose} />
      <RoadMapPart road={road} onClose={onClose} />

      {bitcoinOnly && <p>Wave counts are for Bitcoin only.</p>}
      {chosen && (
        <section
          ref={at === 'count' ? countAt : undefined}
          aria-labelledby={countId}
          className="flex flex-col gap-2"
        >
          <h3 id={countId} className="font-medium">
            {countPhrase(chosen)}
          </h3>
          <FactGrid>
            {invalid && (
              <Fact term="invalid" label={invalid.name} value={invalid.value} note={invalid.note} />
            )}
            <Fact
              term="ranking"
              label={rankedName(chosen.rank)}
              value={likelihoodText(chosen.relative_confidence)}
              note="a ranking, not a probability"
            />
            {targetList.map((t) => (
              <Fact key={t.name} term="target" label={t.name} value={t.value} note={t.note} />
            ))}
          </FactGrid>
          {!replay && countStart(chosen) !== null && (
            <Button
              variant="outline"
              className="h-10 self-start"
              onClick={() => {
                useWholeCount.getState().show(chosen)
                onClose()
              }}
            >
              Whole count
            </Button>
          )}
        </section>
      )}

      {others.length > 0 && (
        <section>
          <h3 className="text-xs text-muted-foreground">
            {others.length} other {others.length === 1 ? 'count' : 'counts'}, share of the ranking
          </h3>
          {others.map((s) => (
            <button
              key={s.scenario_id}
              type="button"
              className="flex min-h-10 w-full items-center gap-2 text-left focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
              onClick={() => {
                useUi.getState().choose({ kind: 'scenario', id: s.scenario_id })
                onClose()
              }}
            >
              <RankBadge rank={s.rank} />
              <span className="min-w-0 flex-1">{countPhrase(s)}</span>
              <span className="price">{likelihoodText(s.relative_confidence)}</span>
            </button>
          ))}
        </section>
      )}

      {(gap || nextRelease) && (
        <FactGrid>
          {gap && close !== null && (
            <Fact
              term="cme-gap"
              value={price(gap.price)}
              note={formatPct(((gap.price - close) / close) * 100)}
            />
          )}
          {nextRelease && <Fact term="release" label="Next release" value={nextRelease} />}
        </FactGrid>
      )}

      {latest && (
        <p className="price">
          {label('open')} {price(latest.bar.open)} · {label('high')} {price(latest.bar.high)} ·{' '}
          {label('low')} {price(latest.bar.low)} · {label('volume')}{' '}
          {formatVolume(latest.bar.volume)}
          {latest.bar.spike && <span className="text-warning"> · {label('price-spike')}</span>}
          {panes.rsi && latest.rsi !== null && ` · RSI ${latest.rsi.toFixed(2)}`}
          {panes.macd && latest.macd && ` · MACD ${latest.macd.macd.toFixed(2)}`}
        </p>
      )}

      <div className="flex flex-wrap gap-2">
        <Button
          variant="outline"
          className="h-10"
          onClick={() => useUi.getState().setMarketSheetOpen(true)}
        >
          Layers
        </Button>
        {PANES.map(([pane, term]) => (
          <Button
            key={pane}
            variant="outline"
            className="h-10 aria-pressed:bg-accent"
            aria-pressed={panes[pane]}
            onClick={() => useUi.getState().togglePane(pane)}
          >
            {label(term)}
          </Button>
        ))}
        {!replay && (
          <Button
            variant="outline"
            className="h-10"
            onClick={() => useReplay.getState().start(instrument, Date.now() / 1000)}
          >
            Replay
          </Button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">Analysis, not advice.</p>
    </div>
  )
}
