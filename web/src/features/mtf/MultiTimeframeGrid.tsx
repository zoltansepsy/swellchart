import { useMemo, type ReactNode } from 'react'

import { DesktopLayout } from '@/features/chart/bar/DesktopLayout'
import { DesktopRows } from '@/features/chart/bar/DesktopRows'
import { ChartCell } from '@/features/mtf/ChartCell'
import { CrosshairHubContext, createCrosshairHub } from '@/features/mtf/crosshairSync'
import { GridHeader } from '@/features/mtf/GridHeader'
import { modelScenarios } from '@/features/mtf/modelScenarios'
import { ReplayBar } from '@/features/mtf/replay/ReplayBar'
import { replayLabel } from '@/features/mtf/replay/text'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { ChartSkeleton } from '@/components/Skeletons'
import { useMainScenarioOrder, useMtfModel } from '@/features/mtf/useMtfModel'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'

interface GridViewProps {
  header: ReactNode
  /** Four cells in reading order: the highest timeframe at top left. */
  cells: ReactNode[]
  footer?: ReactNode
}

/** The 2 × 2 layout: header, four charts with 1 px dividers, and the replay bar. Props only. */
export function MultiTimeframeGridView({ header, cells, footer }: GridViewProps) {
  return (
    <div className="flex size-full flex-col">
      {header}
      <div
        role="group"
        aria-label="Four timeframes"
        className="grid min-h-0 flex-1 grid-cols-2 grid-rows-2 gap-px bg-border"
      >
        {cells.map((cell, i) => (
          <div key={i} className="relative min-h-0 min-w-0 bg-background">
            {cell}
          </div>
        ))}
      </div>
      {footer}
    </div>
  )
}

/**
 * Four timeframes of one instrument: each chart has its own candles and stream, all share one
 * crosshair and one analysis request (the counts, the highlighted tree and the conflicts).
 */
export function MultiTimeframeGrid({ instrument }: { instrument: Instrument }) {
  const model = useMtfModel(instrument, true)
  const hub = useMemo(() => createCrosshairHub(), [])
  const setTimeframe = useUi((s) => s.setTimeframe)
  const setChartLayout = useUi((s) => s.setChartLayout)
  const mainCounts = model.counts(model.main)
  useMainScenarioOrder(mainCounts)

  const waiting = model.replayActive && model.time === null
  const analysed = model.summary?.analysed ?? false
  return (
    <CrosshairHubContext.Provider value={hub}>
      <DesktopLayout
        grid
        chart={(slots) => (
          <MultiTimeframeGridView
            header={
              <GridHeader
                summary={model.summary}
                status={model.status}
                showScenarios={model.showScenarios}
                onRetry={model.retry}
                onShow={(id) => useUi.getState().select({ kind: 'scenario', id })}
                focusNote={model.focusNote}
                replayActive={model.replayActive}
                onReplay={() => useReplay.getState().start(instrument.key, Date.now() / 1000)}
                onSingle={() => setChartLayout('single')}
              />
            }
            cells={model.tfs.map((tf) =>
              waiting ? (
                <ChartSkeleton key={tf} label="replay" />
              ) : (
                <ChartCell
                  key={tf}
                  instrument={instrument}
                  tf={tf}
                  main={tf === model.main}
                  replayTime={model.time}
                  stepTf={model.stepTf}
                  counts={model.counts(tf)}
                  analysed={analysed}
                  syncId={tf}
                  onMakeMain={() => setTimeframe(tf)}
                  extra={
                    tf === model.main
                      ? ({ stream, candles }) => (
                          <DesktopRows
                            grid
                            slots={slots}
                            instrument={instrument}
                            stream={stream}
                            loading={candles.status === 'pending'}
                            scenarios={modelScenarios(model, mainCounts)}
                            replay={
                              model.replayActive && model.time !== null
                                ? replayLabel(model.time, model.stepTf)
                                : null
                            }
                          />
                        )
                      : undefined
                  }
                />
              ),
            )}
            footer={
              model.replayActive && (
                <ReplayBar
                  domain={model.domain}
                  stepTf={model.stepTf}
                  note={model.focusNote}
                  prefetch={model.prefetch}
                />
              )
            }
          />
        )}
      />
    </CrosshairHubContext.Provider>
  )
}
