import { type ReactNode } from 'react'

import { ChartView } from '@/features/chart/ChartView'
import { NoteLines } from '@/features/chart/PhoneNotes'
import type { CandlesState } from '@/features/chart/useCandles'
import { CellBadges } from '@/features/mtf/CellBadges'
import { CellSummaryLine } from '@/features/mtf/CellSummaryLine'
import { cellSentence } from '@/features/mtf/cellSentence'
import { CrosshairSyncLink } from '@/features/mtf/CrosshairSyncLink'
import { ReplayFollow } from '@/features/mtf/replay/ReplayFollow'
import { replayLabel } from '@/features/mtf/replay/text'
import { useReplayCandles } from '@/features/mtf/replay/useReplayCandles'
import type { CellCounts } from '@/features/mtf/summary'
import { countTitle } from '@/features/scenarios/format'
import { createLiveTailStore, type LiveTailStore } from '@/features/prices/liveTail'
import { liveSourceFor } from '@/features/prices/sources'
import { useLiveCandles, type LiveStatus } from '@/features/prices/useLiveCandles'
import { ScenarioLayer } from '@/features/scenarios/chart/ScenarioLayer'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'
import { useUi, type ChartPane } from '@/stores/ui'

/** Nothing is ever dispatched to it: a replay chart has no live tail. */
const REPLAY_TAIL: LiveTailStore = createLiveTailStore()
const NO_LIVE = { store: REPLAY_TAIL, status: 'unavailable' as LiveStatus }

interface ChartCellViewProps {
  instrument: Instrument
  tf: Timeframe
  candles: CandlesState
  live: { store: LiveTailStore; status: LiveStatus }
  panes: Record<ChartPane, boolean>
  logScale?: boolean
  feedStale: boolean
  main: boolean
  /** What this chart draws from the one summary; null: no counts (not analysed, or not loaded). */
  counts: CellCounts | null
  /** Whether the analysis has answered: false while it loads or has failed. */
  analysed: boolean
  /** The hub id of this chart's crosshair link; null: not linked. */
  syncId: string | null
  /** Replay: the time and the step timeframe the label names. */
  replay: { time: number; stepTf: Timeframe } | null
  onMakeMain?: () => void
}

/** One chart of the grid (or the replayed single chart): the chart, counts, links, badges. Props only. */
export function ChartCellView({
  instrument,
  tf,
  candles,
  live,
  panes,
  logScale,
  feedStale,
  main,
  counts,
  analysed,
  syncId,
  replay,
  onMakeMain,
}: ChartCellViewProps) {
  const badges: ReactNode = (
    <CellBadges
      tf={tf}
      main={main}
      counts={counts}
      replayTime={replay?.time ?? null}
      onMakeMain={onMakeMain}
    />
  )
  return (
    <ChartView
      instrument={instrument}
      timeframe={tf}
      candles={candles}
      live={live}
      panes={panes}
      logScale={logScale}
      quiet={!main}
      feedStale={feedStale}
      replay={replay ? { label: replayLabel(replay.time, replay.stepTf) } : undefined}
      phoneNotes={(warnings, reading, button) => (
        <NoteLines
          count={!reading && counts?.highlighted ? countTitle(counts.highlighted) : null}
          warnings={warnings}
          button={button}
        />
      )}
      legendExtra={[{ owner: 'cell', node: badges }]}
      overlays={
        <>
          {counts && (
            <ScenarioLayer
              shown={counts.shown}
              highlighted={counts.highlighted}
              total={counts.total}
            />
          )}
          {syncId && <CrosshairSyncLink id={syncId} />}
          {replay && <ReplayFollow rebased={candles.history} />}
          <CellSummaryLine text={analysed ? cellSentence(tf, counts) : null} />
        </>
      }
    />
  )
}

interface ChartCellProps {
  instrument: Instrument
  tf: Timeframe
  main: boolean
  /** The replay time; null: the live chart. */
  replayTime: number | null
  stepTf: Timeframe
  counts: CellCounts | null
  analysed: boolean
  syncId: string | null
  onMakeMain?: () => void
}

/** A grid cell's data: its own candles (cut at the replay time) and stream, then `ChartCellView`. */
export function ChartCell({ instrument, replayTime, stepTf, ...rest }: ChartCellProps) {
  const panes = useUi((s) => s.panes)
  const logScale = useUi((s) => s.logScale)
  const hasStream = liveSourceFor(instrument) !== null
  const candles = useReplayCandles(instrument.key, rest.tf, replayTime, {
    live: hasStream && replayTime === null,
  })
  // In replay no instrument is passed, so no socket opens.
  const stream = useLiveCandles(replayTime === null ? instrument : undefined, rest.tf, {
    onResume: candles.refreshRecent,
  })
  return (
    <ChartCellView
      {...rest}
      instrument={instrument}
      candles={candles}
      live={replayTime === null ? stream : NO_LIVE}
      panes={panes}
      logScale={logScale}
      feedStale={replayTime === null && instrument.feed_status === 'stale'}
      replay={replayTime === null ? null : { time: replayTime, stepTf }}
    />
  )
}
