/** Everything the rows leave out, in a sheet. */
import { useStore } from 'zustand'

import { BottomSheet } from '@/components/BottomSheet'
import { Fact, FactGrid } from '@/components/Fact'
import { Button } from '@/components/ui/button'
import { rankedName, type Level } from '@/features/chart/bar/levels'
import { useChart, useRegistry } from '@/features/chart/overlays/hooks'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { likelihoodText } from '@/features/scenarios/format'
import { RankBadge } from '@/features/scenarios/RankBadge'
import { countPhrase } from '@/features/scenarios/plain'
import { label } from '@/features/help/terms'
import type { Scenario } from '@/lib/contract'
import { formatPct, formatPrice, formatVolume } from '@/lib/format'
import { useUi, type ChartPane } from '@/stores/ui'

const PANES: [ChartPane, 'volume' | 'rsi' | 'macd'][] = [
  ['volume', 'volume'],
  ['rsi', 'rsi'],
  ['macd', 'macd'],
]

export interface PhoneDetailsProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  instrument: string
  warnings: readonly string[]
  notes: readonly string[]
  /** "Next move: 15m down, 1h up", or null. */
  nextMoves: string | null
  chosen: Scenario | null
  others: readonly Scenario[]
  invalid: Level | null
  targets: readonly Level[]
  nextRelease: string | null
  replay: boolean
}

export function PhoneDetails({
  open,
  onOpenChange,
  instrument,
  warnings,
  notes,
  nextMoves,
  chosen,
  others,
  invalid,
  targets,
  nextRelease,
  replay,
}: PhoneDetailsProps) {
  const { store, decimals, readoutSlots } = useChart()
  const latest = useStore(store, (s) => s.latest)
  const panes = useUi((s) => s.panes)
  const gaps = useRegistry(readoutSlots)
  const price = (v: number) => formatPrice(v, decimals)
  const close = latest?.bar.close ?? null
  const gap =
    close === null
      ? null
      : ([...gaps.values()].find((e) => e.slot === 'gap')?.provider(close) ?? null)

  return (
    <BottomSheet open={open} onOpenChange={onOpenChange} title="Details" snapPoints={[0.6, 0.92]}>
      <div className="flex flex-col gap-4 px-4 pb-6 text-sm">
        {(warnings.length > 0 || notes.length > 0 || nextMoves) && (
          <ul className="flex flex-col gap-1">
            {warnings.map((w) => (
              <li key={w} className="text-warning">
                {w}
              </li>
            ))}
            {notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
            {nextMoves && <li className="text-muted-foreground">{nextMoves}</li>}
          </ul>
        )}

        {chosen && (
          <section className="flex flex-col gap-2">
            <h3 className="font-medium">{countPhrase(chosen)}</h3>
            <FactGrid>
              {invalid && (
                <Fact
                  term="invalid"
                  label={invalid.name}
                  value={invalid.value}
                  note={invalid.note}
                />
              )}
              <Fact
                term="likelihood"
                label={rankedName(chosen.rank)}
                value={likelihoodText(chosen.relative_confidence)}
                note="a ranking, not a probability"
              />
              {targets.map((t) => (
                <Fact key={t.name} term="target" label={t.name} value={t.value} note={t.note} />
              ))}
            </FactGrid>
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
                  onOpenChange(false)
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
    </BottomSheet>
  )
}
