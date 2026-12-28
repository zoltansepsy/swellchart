/**
 * Everything above the chart of a tablet or a desktop, and the reading on it. A child of the chart,
 * like the phone's rows: both read the same figures (`useChartFacts`), in two layouts. The parts
 * are separate so that a view can show less of them.
 */
import { AlertTriangle, Loader2 } from 'lucide-react'
import { createPortal } from 'react-dom'
import { useStore } from 'zustand'

import { PositionChip } from '@/features/account/chart/PositionChip'
import { Hint } from '@/components/Hint'
import { LivePrice } from '@/components/LivePrice'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { TimeframePicker } from '@/app/shell/TimeframePicker'
import { IndicatorsMenu } from '@/features/chart/bar/IndicatorsMenu'
import { invalidLevel, nextTarget } from '@/features/chart/bar/levels'
import { PriceChange } from '@/features/chart/bar/PriceChange'
import { Reading } from '@/features/chart/bar/Reading'
import type { DesktopRow, DesktopSlots } from '@/features/chart/bar/rows'
import { useChartFacts, type ChartFactsProps } from '@/features/chart/bar/useChartFacts'
import { useLasting } from '@/features/chart/bar/useStatus'
import { moodText, type Warning } from '@/features/chart/bar/warnings'
import { LayersMenu } from '@/features/chart/layers/LayersMenu'
import { useChart } from '@/features/chart/overlays/hooks'
import { showContextCard } from '@/features/context/chart/showCard'
import { STATUS_TITLE } from '@/features/chart/readout'
import { baseSymbol } from '@/features/gaps/chart/markets'
import { label } from '@/features/help/terms'
import { instrumentName } from '@/features/instruments/instruments'
import { ChartModeButtons } from '@/features/mtf/ChartModeButtons'
import { RoadMapChip } from '@/features/roadmap/chart/RoadMapChip'
import { ScenarioPicker } from '@/features/scenarios/chart/ScenarioPicker'
import { formatWaveRefs, capitalize } from '@/features/scenarios/notation'
import { DIRECTION_ARROW, scenarioTitle } from '@/features/scenarios/format'
import { calibratedName, countPhrase } from '@/features/scenarios/plain'
import { TrendBadge } from '@/features/trend/TrendBadge'
import { formatPct } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

export interface DesktopRowsProps extends ChartFactsProps {
  slots: DesktopSlots
  /** Older candles are loading or could not be loaded. */
  older?: string | null
  onRetryOlder?: () => void
  /** Over the 2 × 2 grid: the market and its warnings only, and no reading on this chart. */
  grid?: boolean
}

type Facts = ReturnType<typeof useChartFacts>

function MarketRow({
  facts,
  instrument,
  older,
  onRetryOlder,
  grid,
  loading,
  stream,
}: { facts: Facts } & Pick<
  DesktopRowsProps,
  'instrument' | 'older' | 'onRetryOlder' | 'grid' | 'loading' | 'stream'
>) {
  const { store, decimals, timeframe } = useChart()
  const latest = useStore(store, (s) => s.latest)
  const { status, market, live } = facts
  // A start connects for a moment: its "as of" would move the chart for nothing.
  const connectingLong = useLasting(stream === 'connecting')
  const asOf = stream === 'connecting' && !connectingLong ? null : status.asOf
  const pct = latest?.prevClose
    ? ((latest.bar.close - latest.prevClose) / latest.prevClose) * 100
    : null
  // The market's name stands in front already.
  const state = status.line.replace(`${market}, `, '')
  return (
    <div className="flex min-h-11 flex-wrap items-center gap-x-4 gap-y-1 px-3 py-1">
      <p className="flex flex-wrap items-baseline gap-x-2">
        <span className="price text-sm font-semibold">{instrumentName(instrument)}</span>
        {latest ? (
          <>
            <LivePrice
              flush
              noArrow
              value={latest.bar.close}
              decimals={decimals}
              className={cn('text-base font-semibold', status.old && 'text-muted-foreground')}
            />
            {!asOf && pct !== null && (
              <span className={cn('text-xs', pct > 0 && 'text-bull', pct < 0 && 'text-bear')}>
                <PriceChange pct={pct} timeframe={timeframe} replay={!live} />
              </span>
            )}
          </>
        ) : (
          !loading && <span className="text-xs text-muted-foreground">no price</span>
        )}
        <span
          title={live ? STATUS_TITLE[stream] : undefined}
          className={cn(
            'text-xs text-muted-foreground',
            (status.old || status.kind === 'late') && 'text-warning',
          )}
        >
          {state}
          {asOf && `, ${asOf}`}
        </span>
      </p>
      {older && (
        <p role="status" className="flex items-center gap-2 text-xs text-muted-foreground">
          {!onRetryOlder && <Loader2 className="size-3 animate-spin" aria-hidden />}
          {older}
          {onRetryOlder && (
            <Button size="xs" variant="outline" onClick={onRetryOlder}>
              Try again
            </Button>
          )}
        </p>
      )}
      <div className="ml-auto flex flex-wrap items-center gap-2">
        <span className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">{label('candle')}</span>
          <TimeframePicker />
        </span>
        <IndicatorsMenu />
        <LayersMenu />
        {!grid && live && <ChartModeButtons instrument={instrument.key} />}
      </div>
    </div>
  )
}

/** One warning in words; a press says more, and offers what can be done about it. */
function WarningChip({
  warning,
  action,
}: {
  warning: Warning
  action?: { text: string; run: () => void }
}) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="inline-flex min-h-6 max-w-full items-center gap-1 rounded-md border border-warning/50 bg-warning/12 px-2 text-left text-xs focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          <AlertTriangle aria-hidden className="size-3 shrink-0 text-warning" />
          {warning.text}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" aria-label={warning.text} className="w-80 max-w-[90vw] text-xs">
        <p className="font-medium">{warning.text}</p>
        <p className="text-muted-foreground">{warning.detail}</p>
        {action && (
          <Button variant="outline" size="xs" className="mt-2" onClick={action.run}>
            {action.text}
          </Button>
        )}
      </PopoverContent>
    </Popover>
  )
}

/** Warnings first and in full, then the notes. Nothing when there is neither. */
function NotesRow({
  facts,
  instrument,
  grid,
  note,
}: {
  facts: Facts
  instrument: DesktopRowsProps['instrument']
  grid?: boolean
  note: string | null | undefined
}) {
  const layout = useUi((s) => s.layoutMode)
  const showRoadMap = useUi((s) => s.showRoadMap)
  const { warnings, conflicts, context, live } = facts
  // The grid's own header says which candle lengths disagree.
  const disagree = new Set(conflicts.map((c) => c.summary))
  const mood = new Set([moodText(context.words), context.calendar])
  const action = (w: Warning) => {
    const conflict = disagree.has(w.detail) || w.text.startsWith('Disagrees with ')
    if (conflict && layout === 'desktop') {
      return { text: 'Open 4 charts', run: () => useUi.getState().setChartLayout('grid') }
    }
    if (w.text === 'Your position is not drawn') {
      return { text: 'Show it', run: () => useUi.getState().togglePositions() }
    }
    // A desktop has the card in view beside the chart.
    if (mood.has(w.text) && layout === 'tablet') {
      return { text: 'Show Market mood', run: showContextCard }
    }
    return undefined
  }
  const shown = grid ? warnings.filter((w) => !disagree.has(w.detail)) : warnings
  return (
    <>
      {shown.map((w) => (
        <WarningChip key={w.id ?? w.text} warning={w} action={action(w)} />
      ))}
      {live && (
        <>
          <PositionChip instrument={instrument} />
          {baseSymbol(instrument.symbol) === 'BTC' && <TrendBadge />}
          {showRoadMap && <RoadMapChip instrument={instrument} />}
        </>
      )}
      {note && <span className="text-xs text-muted-foreground">{note}</span>}
    </>
  )
}

/** The chosen count: what it reads, the level that cancels it and its next target. */
function CountFacts({ facts }: { facts: Facts }) {
  const { store, decimals } = useChart()
  const close = useStore(store, (s) => s.latest?.bar.close ?? null)
  const { chosen, reached, passed, countName, nextMove } = facts
  if (!chosen) return null
  const invalid = invalidLevel(chosen, close, decimals, passed)
  const target = nextTarget(chosen, reached, close, decimals)
  const measured = chosen.calibrated
  return (
    <>
      <p className="text-xs">
        <span className="text-muted-foreground">{countName}: </span>
        <span className="text-sm font-medium">{countPhrase(chosen)}</span>
        <span className="text-muted-foreground">
          {' · '}
          {scenarioTitle(chosen)}
          {' · '}
          {capitalize(formatWaveRefs(chosen.position, chosen.degree))}
        </span>
      </p>
      {nextMove && (
        <p className="text-xs">
          Next move {DIRECTION_ARROW[nextMove]} {nextMove}
        </p>
      )}
      <p className="flex items-center gap-1 text-xs">
        <Hint term="invalid" name={invalid.name}>
          {invalid.name}
        </Hint>
        <span className="price text-sm text-invalidation">{invalid.value}</span>
        <span className={cn('text-muted-foreground', passed && 'text-warning')}>
          {invalid.note}
        </span>
      </p>
      <p className="flex items-center gap-1 text-xs">
        <Hint term="target" name={target.name}>
          {target.name}
        </Hint>
        <span className="price text-sm text-target">{target.value}</span>
        <span className="text-muted-foreground">{target.note}</span>
      </p>
      {measured && (
        <p className="flex items-center gap-1 text-xs text-muted-foreground">
          <Hint term="calibrated" name={calibratedName(measured)}>
            {calibratedName(measured)}
          </Hint>
          <span className="price">
            {formatPct(measured.probability * 100, 0).replace(/^\+/, '')},{' '}
            {measured.sample_size.toLocaleString('en-US')} cases
          </span>
        </p>
      )}
    </>
  )
}

export function DesktopRows(props: DesktopRowsProps) {
  const { slots, instrument, older, onRetryOlder, grid, loading, scenarios, replayCounts } = props
  const facts = useChartFacts(props)
  const unit = instrument.venue === 'cme' ? 'contracts' : baseSymbol(instrument.symbol)
  const { chosen, showScenarios, status } = facts
  // Always there, so that a change of the price's state is read out once.
  const announced = (
    <p role="status" className="sr-only">
      {status.problems[0]?.text ?? ''}
    </p>
  )
  const rows: Partial<Record<DesktopRow, React.ReactNode>> = {
    market: (
      <>
        {announced}
        <MarketRow
          facts={facts}
          instrument={instrument}
          older={older}
          onRetryOlder={onRetryOlder}
          grid={grid}
          loading={loading}
          stream={props.stream}
        />
      </>
    ),
    counts: (
      <div className="flex min-h-11 items-center px-3 py-1">
        <ScenarioPicker
          state={scenarios}
          off={!showScenarios}
          replay={!facts.live}
          notAnalysed={facts.notAnalysed}
        />
      </div>
    ),
    facts: (
      <div
        data-testid="chart-facts"
        className={cn(
          'flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-1 empty:hidden',
          !grid && 'min-h-10',
        )}
      >
        {!grid && !loading && <CountFacts facts={facts} />}
        {!loading && (
          <NotesRow facts={facts} instrument={instrument} grid={grid} note={replayCounts?.note} />
        )}
      </div>
    ),
  }
  return (
    <>
      {(['market', 'counts', 'facts'] as const).map((name) => {
        const slot = slots[name]
        return slot && rows[name] ? createPortal(rows[name], slot, name) : null
      })}
      {!grid && (
        <Reading
          unit={unit}
          invalid={chosen && chosen.invalidation.price > 0 ? chosen.invalidation.price : null}
        />
      )}
    </>
  )
}
