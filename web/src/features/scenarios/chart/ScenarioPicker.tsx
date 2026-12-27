import { Info } from 'lucide-react'
import { RadioGroup } from 'radix-ui'
import { useContext, useEffect, useId, useState } from 'react'

import { Hint } from '@/components/Hint'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { ChartContext } from '@/features/chart/overlays/context'
import { CalibratedText } from '@/features/scenarios/Calibrated'
import { LikelihoodBar } from '@/features/scenarios/LikelihoodBar'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { RankBadge } from '@/features/scenarios/RankBadge'
import {
  hasLevel,
  levelText,
  likelihoodText,
  patternName,
  scenarioTitle,
} from '@/features/scenarios/format'
import { capitalize, formatWaveRefs } from '@/features/scenarios/notation'
import { WaveInstrumentsNote } from '@/features/scenarios/waveInstruments'
import { useWaveSupport } from '@/features/scenarios/waveSupport'
import { ApiError } from '@/lib/api'
import type { Scenario } from '@/lib/contract'
import { useUi } from '@/stores/ui'

interface ScenarioPickerProps {
  state: ChartScenarios
  decimals: number
}

/** "Count 1, impulse up, wave 3 in progress, 41% relative likelihood": plain labels, no glyphs. */
function chipName(s: Scenario): string {
  const n = s.rank === null || s.rank === undefined ? 'Count' : `Count ${s.rank}`
  return `${n}, ${patternName(s.pattern).toLowerCase()} ${s.direction}, ${s.position}, ${likelihoodText(s.relative_confidence)} relative likelihood`
}

function Chip({ s, extra = false }: { s: Scenario; extra?: boolean }) {
  return (
    <RadioGroup.Item value={s.scenario_id} asChild>
      <Button
        size="xs"
        variant="ghost"
        aria-label={chipName(s)}
        className="gap-1 px-1.5 sm:gap-1.5 sm:px-2 data-[state=checked]:bg-secondary data-[state=checked]:text-secondary-foreground"
        onClick={() => useUi.getState().select({ kind: 'scenario', id: s.scenario_id })}
      >
        <RankBadge rank={s.rank} className={extra ? 'bg-muted text-muted-foreground' : undefined} />
        <LikelihoodBar
          value={s.relative_confidence}
          rank={s.rank}
          className="hidden w-10 sm:block"
        />
        <span className="price">{likelihoodText(s.relative_confidence)}</span>
      </Button>
    </RadioGroup.Item>
  )
}

/** Nothing stored: say why when the market is one the engine does not run on. */
function NoCounts({ timeframe }: { timeframe: string }) {
  const instrument = useUi((s) => s.instrument)
  const { supported, runsOn } = useWaveSupport(instrument)
  return (
    <p className="pt-1 text-xs text-muted-foreground">
      {supported === false && runsOn.length > 0 ? (
        <WaveInstrumentsNote runsOn={runsOn} />
      ) : (
        <>No wave counts on {timeframe} yet</>
      )}
    </p>
  )
}

/**
 * The top-five picker in the chart legend: one tab stop, arrows move between counts and select.
 * Bars show relative likelihood among the current counts, not probabilities.
 */
export function ScenarioPicker({ state, decimals }: ScenarioPickerProps) {
  const captionId = useId()
  const [aboutOpen, setAboutOpen] = useState(false)
  const timeframe = useUi((s) => s.timeframe)
  // The "Whole count" button makes its row wider: no chart name may lie under that row's texts.
  const chart = useContext(ChartContext)
  const [wholeRow, setWholeRow] = useState<HTMLDivElement | null>(null)
  useEffect(() => {
    if (!chart || !wholeRow) return
    const element = chart.chart.chartElement()
    const measure = () => {
      const pane = element.getBoundingClientRect()
      // None on a phone: the picker lies in a sheet there, and the button behind the (i).
      const boxes = [...wholeRow.children].flatMap((child) => {
        const at = child.getBoundingClientRect()
        return at.width > 1 && at.height > 1
          ? [{ x: at.left - pane.left, y: at.top - pane.top, w: at.width, h: at.height }]
          : []
      })
      chart.controller.labels.setReserved('whole-count-row', boxes)
    }
    measure()
    const observer = new ResizeObserver(measure)
    // The legend grows and shrinks around the row, and the chart with the window.
    observer.observe(element)
    const legend = wholeRow.closest('[data-chart-legend]')
    if (legend) observer.observe(legend)
    return () => {
      observer.disconnect()
      chart.controller.labels.setReserved('whole-count-row', [])
    }
  }, [chart, wholeRow])

  if (state.status === 'pending') {
    return (
      <div className="flex gap-1 pt-1" role="status">
        <span className="sr-only">Loading wave counts</span>
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-6 w-16" />
        ))}
      </div>
    )
  }
  if (state.status === 'error') {
    const notYet = state.error instanceof ApiError && state.error.status === 501
    return (
      <p className="flex items-center gap-2 pt-1 text-xs text-muted-foreground">
        {notYet ? 'Wave counts are not available yet' : 'Wave counts unavailable'}
        {!notYet && (
          <Button size="xs" variant="outline" onClick={state.retry}>
            Retry
          </Button>
        )}
      </p>
    )
  }
  if (state.top.length === 0) return <NoCounts timeframe={timeframe} />

  const { highlighted, extra } = state
  return (
    <div className="flex min-w-0 flex-col gap-1 pt-1">
      {/* `contents` on a phone: an empty row would push the chips down by the gap. */}
      <div ref={setWholeRow} className="contents sm:flex sm:items-center sm:gap-2">
        <p id={captionId} className="sr-only text-xs text-muted-foreground sm:not-sr-only">
          Relative likelihood among current counts
        </p>
        {/* On the caption's line, so that the legend grows neither taller nor wider. */}
        {highlighted && (
          <span className="-my-1 hidden shrink-0 items-center gap-1 sm:flex">
            <Button
              size="xs"
              variant="outline"
              onClick={() => useWholeCount.getState().show(highlighted)}
            >
              Whole count
            </Button>
            <Hint term="whole-count" bare />
          </span>
        )}
      </div>
      <div className="flex min-w-0 items-center gap-1">
        <RadioGroup.Root
          aria-label="Wave counts"
          aria-describedby={captionId}
          value={highlighted?.scenario_id ?? ''}
          onValueChange={state.select}
          orientation="horizontal"
          loop
          className="flex min-w-0 flex-nowrap items-center gap-1 overflow-x-auto sm:flex-wrap sm:overflow-visible"
        >
          {state.top.map((s) => (
            <Chip key={s.scenario_id} s={s} />
          ))}
          {extra && (
            <>
              <span aria-hidden className="mx-0.5 h-4 w-px bg-border" />
              <Chip s={extra} extra />
            </>
          )}
        </RadioGroup.Root>
        {/* A phone has no room beside the chips: the button waits behind the (i). */}
        <Popover open={aboutOpen} onOpenChange={setAboutOpen}>
          <PopoverTrigger asChild>
            <Button
              size="icon-xs"
              variant="ghost"
              aria-label="About the bars, and Whole count"
              className="size-10 shrink-0 sm:hidden"
            >
              <Info aria-hidden />
            </Button>
          </PopoverTrigger>
          <PopoverContent className="flex w-56 flex-col gap-3 p-2 text-xs">
            Relative likelihood among current counts, not a probability.
            {highlighted?.calibrated && <CalibratedText figure={highlighted.calibrated} />}
            {highlighted && (
              <>
                <Button
                  size="xs"
                  variant="outline"
                  className="h-10"
                  onClick={() => {
                    setAboutOpen(false)
                    useWholeCount.getState().show(highlighted)
                  }}
                >
                  Whole count
                </Button>
                Zooms out until the count's first wave and the newest candle are both on screen.
              </>
            )}
          </PopoverContent>
        </Popover>
      </div>
      {highlighted && (
        <p className="hidden text-xs md:block">
          <span className="font-medium">{scenarioTitle(highlighted)}</span>
          <span className="text-muted-foreground">
            {' · '}
            {capitalize(formatWaveRefs(highlighted.position, highlighted.degree))}
            {' · '}
          </span>
          <span className="price text-invalidation">
            {hasLevel(highlighted.invalidation.price) ? 'Inv ' : 'Inv: '}
            {levelText(highlighted.invalidation.price, decimals)}
          </span>
          {highlighted.calibrated && (
            <span className="price text-muted-foreground">
              {' · '}calibrated {Math.round(highlighted.calibrated.probability * 100)}%, n{' '}
              {highlighted.calibrated.sample_size.toLocaleString('en-US')}
            </span>
          )}
        </p>
      )}
    </div>
  )
}
