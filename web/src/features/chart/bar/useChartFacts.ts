/**
 * What the rows around the chart say: one reading for the phone's rows and the wider screens', so
 * that both name the same price, warnings, count and levels.
 */
import { useStore } from 'zustand'

import { sizeText } from '@/features/account/text'
import { useDrawnPositions } from '@/features/account/chart/useDrawn'
import { unreachable, type ChartPosition } from '@/features/account/queries'
import { TF_SECONDS } from '@/features/chart/candles'
import type { Risk } from '@/features/chart/bar/position'
import { priceStatus, useLasting, useUpdatesPaused } from '@/features/chart/bar/useStatus'
import { phoneWarnings } from '@/features/chart/bar/warnings'
import { useChart } from '@/features/chart/overlays/hooks'
import { useClosedClose } from '@/features/chart/useClosedClose'
import { useReleaseNow } from '@/features/context/api'
import { useContextWords } from '@/features/context/chart/useContextWords'
import { nextPerEvent } from '@/features/context/releases'
import { baseSymbol } from '@/features/gaps/chart/markets'
import {
  instrumentLabel,
  instrumentName,
  staleInstruments,
  useInstruments,
} from '@/features/instruments/instruments'
import { useAccountOutage } from '@/features/live/useAccountOutage'
import { otherSide } from '@/features/mtf/conflicts'
import { useAnalysisSummary, usableAt } from '@/features/mtf/summary'
import { usePlanList } from '@/features/plans/api'
import { lastStreamedAt } from '@/features/prices/lastStreamed'
import type { LiveStatus } from '@/features/prices/useLiveCandles'
import { useShownRoadMap } from '@/features/roadmap/chart/useShownRoadMap'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { useReachedTargets } from '@/features/scenarios/chart/useReachedTargets'
import { passedWarning, shortPhrase } from '@/features/scenarios/plain'
import { invalidationSide } from '@/features/scenarios/chart/drawing'
import { useWaveSupport } from '@/features/scenarios/waveSupport'
import { useTrendFilter } from '@/features/trend/api'
import { isFlat, limitText, utcDay } from '@/features/trend/text'
import type { Conflict } from '@/lib/analysis'
import type { Direction } from '@/lib/contract'
import { formatClock, formatPrice } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'

/** What replay knows of its counts, which the live screen reads from their query. */
export interface ReplayCounts {
  /** All counts at that time, the drawn ones and the rest. */
  total: number
  /** False: nothing was analysed on this candle length by then. */
  analysed: boolean
  /** "Counts as of 24 Dec 12:00", when they are older than the replay time. */
  note: string | null
  /** What the counts of that time expect next, and with which candle lengths they disagree. */
  nextMove?: Direction | null
  conflicts?: readonly Conflict[]
}

export interface ChartFactsProps {
  instrument: Instrument
  scenarios: ChartScenarios
  /** The chart's price stream; none in replay. */
  stream: LiveStatus
  /** Older candles are loading or could not be loaded. */
  older?: string | null
  /** "Replay, up to 25 Dec 16:00". */
  replay?: string | null
  replayCounts?: ReplayCounts
  /** The candles are not there yet: the rows keep their height with nothing to read. */
  loading?: boolean
}

export function useChartFacts(
  { instrument, scenarios, stream, replay = null, replayCounts, loading }: ChartFactsProps,
  /** `risk`: also ask what each position can lose (only the phone says it). */
  { risk: wantRisk = false } = {},
) {
  const { store, timeframe, decimals } = useChart()
  const panes = useUi((s) => s.panes)
  const showScenarios = useUi((s) => s.showScenarios)
  const showPositions = useUi((s) => s.showPositions)
  // Nothing here follows the price: a tick renders only the small parts that show it.
  const priced = useStore(store, (s) => s.latest !== null)
  // The newest candle's time: a running one only says when it opened.
  const candle = useStore(store, (s) => {
    if (!s.latest) return null
    const opened = s.latest.bar.time * 1000
    const closed = opened + TF_SECONDS[timeframe] * 1000
    return closed <= Date.now() ? closed : opened
  })
  const instruments = useInstruments().data

  const live = !replay
  const market = instrumentLabel(instrument)
  const reconnectingLong = useLasting(live && stream === 'reconnecting')
  const status = priceStatus({
    instrument,
    market,
    replay,
    stream,
    reconnectingLong,
    streamed: lastStreamedAt(instrument.key),
    candle,
    priced: priced || Boolean(loading),
  })
  const updatesPaused = useUpdatesPaused()

  const drawn = useDrawnPositions(true)
  const here = live ? (drawn?.positions.filter((p) => p.instrument === instrument.key) ?? []) : []
  const elsewhere = live
    ? (drawn?.positions.filter(
        (p) =>
          p.instrument !== instrument.key &&
          baseSymbol(p.instrument.split('@')[0]!) === baseSymbol(instrument.symbol),
      ) ?? [])
    : []
  const outage = useAccountOutage()
  // What each position can lose is the server's figure, the one the plans show.
  const plans = usePlanList(
    { limit: 1 },
    { enabled: wantRisk && here.length > 0, refetchInterval: 60_000 },
  )
  const risk = (p: ChartPosition): Risk => {
    if (!plans.data) return plans.isError ? 'failed' : 'loading'
    return plans.data.portfolio.positions?.find(
      (r) => r.symbol === p.symbol && r.position_idx === p.position_idx,
    )
  }

  const riskFailed = here.length > 0 && unreachable(plans)

  const counted = showScenarios && scenarios.status === 'success'
  const chosen = counted ? scenarios.highlighted : null
  const reached = useReachedTargets(chosen)
  const last = useClosedClose()
  const passed = chosen !== null && passedWarning(chosen, last) !== null

  const found = usableAt(
    useAnalysisSummary(instrument.key, {
      asOf: null,
      focus: null,
      focusTf: null,
      enabled: live,
    }).data,
    null,
  )
  // Nothing of today stands in a replay, not even from a cache.
  const summary = live ? found : null
  // A replay's counts bring their own; the live screen reads them from the summary.
  const conflicts = !showScenarios
    ? []
    : live
      ? (summary?.conflicts.filter(
          (c) => c.higher_timeframe === timeframe || c.lower_timeframe === timeframe,
        ) ?? [])
      : (replayCounts?.conflicts ?? [])
  const nextMove = showScenarios && replay ? (replayCounts?.nextMove ?? null) : null
  const context = useContextWords(instrument)
  const releases = useReleaseNow()
  const next = live && releases.data ? nextPerEvent(releases.data, releases.now)[0] : undefined
  const trend = useTrendFilter()
  const state = baseSymbol(instrument.symbol) === 'BTC' && live ? trend.data?.state : null
  const road = useShownRoadMap(instrument.key)

  const { warnings, notes } = phoneWarnings({
    price: status.problems,
    positions: here,
    positionsDrawn: showPositions,
    readAt: drawn?.asOf ?? null,
    outage: live ? outage : null,
    passed:
      live && passed && chosen
        ? {
            side: last!.price === chosen.invalidation.price ? 'at' : invalidationSide(chosen),
            level: formatPrice(chosen.invalidation.price, decimals),
          }
        : null,
    conflicts: live ? conflicts : [],
    replayDisagrees:
      !live && conflicts.length > 0
        ? {
            with: [...new Set(conflicts.map((c) => otherSide(c, timeframe)))],
            detail: conflicts.map((c) => c.summary).join(' '),
          }
        : null,
    market: live ? context.words : [],
    calendar: live ? context.calendar : null,
    trend: state
      ? {
          flat: isFlat(state.size_limit),
          limit: limitText(state.size_limit),
          // A refresh that failed leaves the last answer, which may no longer be the current one.
          oldSince: trend.data?.stale || trend.isError ? utcDay(state.known_at) : null,
        }
      : null,
    others: live
      ? staleInstruments(instruments)
          .filter((i) => i.key !== instrument.key)
          .map((i) => ({
            text: `${instrumentName(i)}: no new price${i.last_bar_close ? ` since ${formatClock(i.last_bar_close)}` : ''}`,
            detail: 'Its levels and alerts wait for the next price.',
          }))
      : [],
    updatesPaused: live && updatesPaused,
    road: live ? (road.map?.name ?? null) : null,
    elsewhere:
      here.length === 0 && elsewhere.length > 0
        ? `Bybit perpetual: ${
            elsewhere.length > 1
              ? `${elsewhere.length} positions`
              : `${elsewhere[0]!.side} ${sizeText(elsewhere[0]!.qty, elsewhere[0]!.symbol)}`
          }`
        : null,
  })
  if (replayCounts?.note)
    notes.push({ text: replayCounts.note, detail: 'No newer count was stored by this time.' })

  const levels = chosen && { scenario: chosen, reached, passed }

  // A market the engine does not run on names no count at all.
  const support = useWaveSupport(instrument.key)
  const unsupported = support.bitcoinOnly || support.supported === false
  const rank = chosen?.rank
  const total = replayCounts?.total ?? scenarios.all.length
  const notAnalysed = replayCounts?.analysed === false && scenarios.status === 'success'
  const countName = unsupported
    ? ''
    : !showScenarios || scenarios.status === 'error'
      ? 'Wave counts'
      : rank && rank > 1
        ? `Wave count ${rank} of ${total}`
        : 'Main wave count'
  const phrase = unsupported
    ? ''
    : !showScenarios
      ? 'switched off'
      : scenarios.status === 'error'
        ? 'not loaded'
        : chosen
          ? shortPhrase(chosen)
          : notAnalysed
            ? 'not analysed'
            : scenarios.status === 'success'
              ? `none on ${timeframe}`
              : ''

  return {
    status,
    market,
    live,
    priced,
    reconnectingLong,
    updatesPaused,
    drawn,
    here,
    elsewhere,
    panes,
    risk,
    riskFailed,
    counted,
    chosen,
    reached,
    passed,
    summary,
    conflicts,
    nextMove,
    context,
    releases,
    next,
    road,
    warnings,
    notes,
    levels,
    countName,
    phrase,
    notAnalysed,
    unsupported,
    showScenarios,
  }
}
