import { useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

import { ChartView } from '@/features/chart/ChartView'
import { olderState } from '@/features/chart/bar/older'
import { CellReading, CompactCellReading } from '@/features/chart/bar/Reading'
import type { CandlesState } from '@/features/chart/useCandles'
import { CellHead } from '@/features/mtf/CellHead'
import { useSmallCell } from '@/features/mtf/useSmallCell'
import { CellSummaryLine } from '@/features/mtf/CellSummaryLine'
import { cellSentence } from '@/features/mtf/cellSentence'
import { CrosshairSyncLink } from '@/features/mtf/CrosshairSyncLink'
import { ReplayFollow } from '@/features/mtf/replay/ReplayFollow'
import { replayLabel } from '@/features/mtf/replay/text'
import { useReplayCandles } from '@/features/mtf/replay/useReplayCandles'
import type { CellCounts } from '@/features/mtf/summary'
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
  /** A single replayed chart: the rows around it, in place of a head of its own. */
  rows?: (state: CellState) => ReactNode
  /** Also drawn from this chart: the grid's rows, from its main chart. */
  extra?: (state: CellState) => ReactNode
}

/** What the rows read from the chart they belong to. */
export interface CellState {
  stream: LiveStatus
  candles: CandlesState
}

/** One chart of the grid (or the replayed single chart): the chart, counts, links, badges. Props only. */
export function ChartCellView({
  instrument,
  tf,
  candles,
  live,
  panes,
  logScale,
  main,
  counts,
  analysed,
  syncId,
  replay,
  onMakeMain,
  rows,
  extra,
}: ChartCellViewProps) {
  const [head, setHead] = useState<HTMLDivElement | null>(null)
  const [cell, setCell] = useState<HTMLDivElement | null>(null)
  const small = useSmallCell(cell)
  const own = rows === undefined
  const state = { stream: live.status, candles }
  return (
    <div ref={setCell} className="flex size-full flex-col">
      {own && (
        <CellHead
          tf={tf}
          main={main}
          counts={counts}
          replayTime={replay?.time ?? null}
          onMakeMain={onMakeMain}
          reading={setHead}
          older={olderState(candles).older}
          onRetryOlder={olderState(candles).retry}
          stream={live.status}
        />
      )}
      <div className="relative min-h-0 flex-1">
        <ChartView
          instrument={instrument}
          timeframe={tf}
          candles={candles}
          live={live}
          panes={panes}
          logScale={logScale}
          quiet={!main}
          replay={replay ? { label: replayLabel(replay.time, replay.stepTf) } : undefined}
          overlays={
            <>
              {rows?.(state)}
              {extra?.(state)}
              {head &&
                (small ? <CompactCellReading head={head} /> : createPortal(<CellReading />, head))}
              {counts && (
                <ScenarioLayer
                  shown={counts.shown}
                  highlighted={counts.highlighted}
                  total={counts.total}
                  hidePassed
                />
              )}
              {syncId && <CrosshairSyncLink id={syncId} />}
              {replay && <ReplayFollow rebased={candles.history} />}
              <CellSummaryLine text={analysed ? cellSentence(tf, counts) : null} />
            </>
          }
        />
      </div>
    </div>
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
  rows?: (state: CellState) => ReactNode
  extra?: (state: CellState) => ReactNode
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
      replay={replayTime === null ? null : { time: replayTime, stepTf }}
    />
  )
}
