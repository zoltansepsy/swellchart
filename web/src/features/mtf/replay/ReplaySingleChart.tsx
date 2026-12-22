import { ChartSkeleton } from '@/components/Skeletons'
import { ChartCell } from '@/features/mtf/ChartCell'
import { ReplayBar } from '@/features/mtf/replay/ReplayBar'
import { useMainScenarioOrder, useMtfModel } from '@/features/mtf/useMtfModel'
import type { Instrument } from '@/lib/market'

/** Replay outside the grid: the main timeframe's chart cut at the replay time, and the bar. */
export function ReplaySingleChart({ instrument }: { instrument: Instrument }) {
  const model = useMtfModel(instrument, false)
  const counts = model.counts(model.main)
  useMainScenarioOrder(counts)
  return (
    <div className="flex size-full flex-col">
      <div className="relative min-h-0 flex-1">
        {model.time === null ? (
          <ChartSkeleton label="replay" />
        ) : (
          <ChartCell
            instrument={instrument}
            tf={model.main}
            main
            replayTime={model.time}
            stepTf={model.stepTf}
            counts={counts}
            analysed={model.summary?.analysed ?? false}
            syncId={null}
          />
        )}
      </div>
      <ReplayBar
        domain={model.domain}
        stepTf={model.stepTf}
        note={model.focusNote}
        prefetch={model.prefetch}
      />
    </div>
  )
}
