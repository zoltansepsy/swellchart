import { PHONE_LANDSCAPE_QUERY } from '@/app/layout'
import { ChartSkeleton } from '@/components/Skeletons'
import { PhoneLayout } from '@/features/chart/bar/PhoneLayout'
import { PhoneRows } from '@/features/chart/bar/PhoneRows'
import type { PhoneSlots } from '@/features/chart/bar/rows'
import { ChartCell } from '@/features/mtf/ChartCell'
import { ReplayBar } from '@/features/mtf/replay/ReplayBar'
import { useMainScenarioOrder, useMtfModel } from '@/features/mtf/useMtfModel'
import { countsText, phoneReplayLabel } from '@/features/mtf/replay/text'
import type { CellCounts } from '@/features/mtf/summary'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'

/** "Counts as of …" when the counts are older than the replay time, as a grid cell says it. */
function countsNote(counts: CellCounts | null, time: number, tf: Timeframe): string | null {
  const at = counts?.asOf ? Date.parse(counts.asOf) / 1000 : null
  return at !== null && at < time ? countsText(at, tf) : null
}

/** Replay outside the grid: the main timeframe's chart cut at the replay time, and the bar. */
export function ReplaySingleChart({ instrument }: { instrument: Instrument }) {
  const model = useMtfModel(instrument, false)
  const counts = model.counts(model.main)
  useMainScenarioOrder(counts)
  const phone = useUi((s) => s.layoutMode === 'phone')
  const landscape = useMediaQuery(PHONE_LANDSCAPE_QUERY)
  const chart = (slots?: PhoneSlots) =>
    model.time === null ? (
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
        rows={
          phone && slots ? (
            <PhoneRows
              slots={slots}
              instrument={instrument}
              replay={phoneReplayLabel(model.time, model.stepTf)}
              stream="unavailable"
              replayCounts={{
                total: counts?.total ?? 0,
                analysed: counts !== null,
                note: countsNote(counts, model.time, model.main),
              }}
              scenarios={{
                status: model.status,
                error: null,
                retry: model.retry,
                all: counts?.shown ? [...counts.shown] : [],
                top: counts ? counts.shown.slice(0, 5) : [],
                shown: counts ? [...counts.shown] : [],
                highlighted: counts?.highlighted ?? null,
                extra: null,
                select: () => {},
              }}
            />
          ) : undefined
        }
      />
    )
  const bar = (
    <ReplayBar
      domain={model.domain}
      stepTf={model.stepTf}
      note={model.focusNote}
      prefetch={model.prefetch}
    />
  )
  if (phone) {
    return (
      <PhoneLayout instrument={instrument.key} landscape={landscape} chart={chart} footer={bar} />
    )
  }
  return (
    <div className="flex size-full flex-col">
      <div className="relative min-h-0 flex-1">{chart()}</div>
      {bar}
    </div>
  )
}
