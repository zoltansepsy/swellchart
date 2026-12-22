import { useMemo } from 'react'

import { useChart } from '@/features/chart/overlays/hooks'
import { gapKeys, useGapList } from '@/features/gaps/api'
import { CME_LOOK, FVG_LOOK } from '@/features/gaps/chart/GapBandPrimitive'
import { GapBandsLayer } from '@/features/gaps/chart/GapBandsLayer'
import { gapMarketFor } from '@/features/gaps/chart/markets'
import {
  cmeBands,
  fvgBands,
  fvgSummary,
  gapSummary,
  nearestOpen,
} from '@/features/gaps/chart/model'
import { useRefetchOnNewBar } from '@/features/gaps/chart/useRefetchOnNewBar'
import { useShowMinorGaps } from '@/features/gaps/settings'
import { useInstruments } from '@/features/instruments/instruments'
import { pivotKeys, usePivots } from '@/features/pivots/api'
import { pivotMarks, pivotSummary } from '@/features/pivots/chart/model'
import { PivotLayer } from '@/features/pivots/chart/PivotLayer'
import type { Timeframe } from '@/lib/contract'
import type { Gap, GapQuery } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'

const byId = (gaps: readonly Gap[]) => new Map(gaps.map((g) => [g.id, g]))

/**
 * The market overlays of a chart: CME gaps, FVGs and pivots. Queries run only for what is turned
 * on; a failed or missing query draws nothing and adds no summary line.
 */
export function ChartMarketOverlays({
  instrument,
  timeframe,
}: {
  instrument: Instrument
  timeframe: Timeframe
}) {
  const { decimals, store } = useChart()
  const showGaps = useUi((s) => s.showGaps)
  const showFvgs = useUi((s) => s.showFvgs)
  const sensitivity = useUi((s) => s.pivotSensitivity)
  const showMinor = useShowMinorGaps()
  const instruments = useInstruments().data ?? []
  const market = gapMarketFor(instrument, instruments)

  const cmeQuery: GapQuery = {
    instrument: market ? [market.key] : undefined,
    kind: ['cme_session', 'maintenance'],
    tier: showMinor ? undefined : ['primary'],
    hidden: 'visible',
    limit: 2000,
  }
  const fvgQuery: GapQuery = {
    instrument: [instrument.key],
    kind: ['fvg'],
    tf: [timeframe],
    status: ['open', 'partial'],
    limit: 2000,
  }
  const cme = useGapList(cmeQuery, { enabled: showGaps && market !== null })
  const fvgEnabled = showFvgs && timeframe !== '1w' && instrument.venue !== 'cme'
  const fvg = useGapList(fvgQuery, { enabled: fvgEnabled })
  const pivots = usePivots(instrument.key, timeframe, sensitivity === 'off' ? null : sensitivity)

  useRefetchOnNewBar([
    gapKeys.list(fvgQuery),
    ...(sensitivity === 'off' ? [] : [pivotKeys.level(instrument.key, timeframe, sensitivity)]),
  ])

  const approximate = market?.approximate ?? false
  const cmeGaps = showGaps && market ? cme.data?.gaps : undefined
  const cmeBandList = useMemo(
    () => (cmeGaps ? cmeBands(cmeGaps, { tf: timeframe, approximate, decimals }) : []),
    [cmeGaps, timeframe, approximate, decimals],
  )
  const cmeById = useMemo(() => byId(cmeGaps ?? []), [cmeGaps])
  const cmeText = useMemo(() => {
    const price = store.getState().latest?.bar.close ?? null
    return gapSummary(
      cmeBandList,
      price === null ? null : nearestOpen(cmeBandList, price),
      price,
      decimals,
      market?.key ?? '',
    )
  }, [cmeBandList, decimals, market?.key, store])

  const fvgGaps = fvgEnabled ? fvg.data?.gaps : undefined
  const fvgBandList = useMemo(
    () => (fvgGaps ? fvgBands(fvgGaps, { tf: timeframe, decimals }) : []),
    [fvgGaps, timeframe, decimals],
  )
  const fvgById = useMemo(() => byId(fvgGaps ?? []), [fvgGaps])
  const fvgText = useMemo(() => fvgSummary(fvgBandList, timeframe), [fvgBandList, timeframe])

  const level = pivots.data?.levels[0]
  const marks = useMemo(() => pivotMarks(level), [level])
  const pivotText = useMemo(() => pivotSummary(level, decimals), [level, decimals])

  // Attach order is z-order within 'bottom': CME bands lie over FVGs.
  return (
    <>
      {showFvgs && (
        <GapBandsLayer
          owner="fvgs"
          look={FVG_LOOK}
          bands={fvgBandList}
          gaps={fvgById}
          primary={false}
          summary={fvgText}
        />
      )}
      {showGaps && (
        <GapBandsLayer
          owner="gaps"
          look={CME_LOOK}
          bands={cmeBandList}
          gaps={cmeById}
          primary
          summary={cmeText}
        />
      )}
      {sensitivity !== 'off' && <PivotLayer marks={marks} summary={pivotText} />}
    </>
  )
}
