/**
 * Everything around a phone's chart. A child of the chart, so that it reads the same candles and
 * levels; the rows are portalled into the places the screen gives them.
 */
import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useStore } from 'zustand'

import { sizeText } from '@/features/account/text'
import { useDrawnPositions } from '@/features/account/chart/useDrawn'
import { unreachable, type ChartPosition } from '@/features/account/queries'
import { TF_SECONDS } from '@/features/chart/candles'
import { PhoneDetails, type DetailsAt } from '@/features/chart/bar/PhoneDetails'
import { FactsSkeleton, PhoneFacts, PhoneLine } from '@/features/chart/bar/PhoneFacts'
import { PhoneNotes } from '@/features/chart/bar/PhoneNotes'
import { PhonePeek } from '@/features/chart/bar/PhonePeek'
import { PhonePosition } from '@/features/chart/bar/PhonePosition'
import type { Risk } from '@/features/chart/bar/position'
import type { PhoneRow, PhoneSlots } from '@/features/chart/bar/rows'
import { priceStatus, useLasting, useUpdatesPaused } from '@/features/chart/bar/useStatus'
import { phoneWarnings } from '@/features/chart/bar/warnings'
import { useChart } from '@/features/chart/overlays/hooks'
import { useClosedClose } from '@/features/chart/useClosedClose'
import { useReleaseNow } from '@/features/context/api'
import { useContextWords } from '@/features/context/chart/useContextWords'
import { nextPerEvent, RELEASE_SHORT, whenText } from '@/features/context/releases'
import { baseSymbol } from '@/features/gaps/chart/markets'
import {
  instrumentLabel,
  instrumentName,
  staleInstruments,
  useInstruments,
} from '@/features/instruments/instruments'
import { useAccountOutage } from '@/features/live/useAccountOutage'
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
import { useMediaQuery } from '@/hooks/useMediaQuery'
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
}

export interface PhoneRowsProps {
  slots: PhoneSlots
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

/** A low phone: the app area is under 700 px, as the header and the tabs take 105 of the screen. */
const LOW_QUERY = '(max-height: 804px)'

/** The folded indicators' values, which follow the price on their own. */
function Indicators() {
  const { store } = useChart()
  const rsi = useStore(store, (s) => s.latest?.rsi ?? null)
  const macd = useStore(store, (s) => s.latest?.macd?.macd ?? null)
  return ` · RSI ${rsi?.toFixed(2) ?? '–'} · MACD ${macd?.toFixed(2) ?? '–'}`
}

export function PhoneRows({
  slots,
  instrument,
  scenarios,
  stream,
  older,
  replay = null,
  replayCounts,
  loading,
}: PhoneRowsProps) {
  const { controller, store, decimals, timeframe } = useChart()
  const [sheet, setSheet] = useState<DetailsAt | null>(null)
  // A count, a marker or the market sheet opened from here takes the sheet's place.
  const covered = useUi((s) => s.detailSheetOpen || s.marketSheetOpen)
  if (covered && sheet) setSheet(null)
  const showScenarios = useUi((s) => s.showScenarios)
  const showPositions = useUi((s) => s.showPositions)
  const panes = useUi((s) => s.panes)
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
  const plans = usePlanList({ limit: 1 }, { enabled: here.length > 0, refetchInterval: 60_000 })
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
  const conflicts =
    showScenarios && summary
      ? summary.conflicts.filter(
          (c) => c.higher_timeframe === timeframe || c.lower_timeframe === timeframe,
        )
      : []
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
    conflicts,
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
  const texts = warnings.map((w) => w.text)

  const levels = chosen && { scenario: chosen, reached, passed }

  // The candles first; the own stops, entries and nearest take profits where they fit.
  const wanted = here
    .flatMap((p) => [
      p.exits.find((e) => e.kind === 'stop')?.price ?? null,
      p.entry_price,
      p.exits.find((e) => e.kind === 'take_profit')?.price ?? null,
    ])
    .join('|')
  useEffect(() => {
    controller.setPhoneScale(wanted.split('|').map((v) => (v === '' ? null : Number(v))))
    return () => controller.setPhoneScale(null)
  }, [controller, wanted])

  // A market the engine does not run on names no count at all.
  const support = useWaveSupport(instrument.key)
  const unsupported = support.bitcoinOnly || support.supported === false
  const low = useMediaQuery(LOW_QUERY)
  useEffect(() => {
    controller.setCompactVolume(low)
    return () => controller.setCompactVolume(false)
  }, [controller, low])
  // Two positions and both indicators leave a low screen no room for candles.
  const crowded = low && here.length > 1
  const folded = crowded && panes.rsi && panes.macd
  useEffect(() => {
    controller.setFoldedIndicators(folded)
    return () => controller.setFoldedIndicators(false)
  }, [controller, folded])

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

  const openTop = () => setSheet('top')
  // Always there, so that a change of the price's state is read out once.
  const announced = (
    <p role="status" className="sr-only">
      {status.problems[0]?.text ?? ''}
    </p>
  )
  const rows: Record<PhoneRow, React.ReactNode> = {
    line: (
      <>
        {announced}
        <PhoneLine status={status} warnings={texts} onOpen={openTop} />
      </>
    ),
    facts: (
      <>
        {announced}
        {loading ? (
          <FactsSkeleton />
        ) : (
          <PhoneFacts
            status={status}
            older={older ?? null}
            countName={countName}
            countPhrase={phrase}
            onCount={() => setSheet('count')}
          />
        )}
      </>
    ),
    warnings: (
      <PhoneNotes
        warnings={texts}
        notes={notes.map((n) => n.text)}
        old={status.kind === 'stale' || (status.kind === 'reconnecting' && reconnectingLong)}
        onOpen={openTop}
      />
    ),
    lengths: null,
    // Filled by the whole count's own layer.
    view: null,
    position: (
      <>
        <PhonePosition
          positions={crowded ? here.slice(0, 1) : here}
          risk={risk}
          riskFailed={riskFailed}
          marginMode={drawn?.marginMode ?? null}
          readAt={drawn?.asOf ?? null}
        />
        {/* A low screen: the other positions and the folded indicators in one line. */}
        {crowded && (
          <button
            type="button"
            onClick={openTop}
            className="price min-h-10 w-full border-t px-3 text-left text-xs focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none focus-visible:ring-inset"
          >
            +{here.length - 1} more {here.length === 2 ? 'position' : 'positions'}
            {folded && <Indicators />}
          </button>
        )}
      </>
    ),
    peek: loading ? (
      <FactsSkeleton />
    ) : (
      <PhonePeek
        scenarios={scenarios}
        enabled={showScenarios}
        empty={notAnalysed ? 'Not analysed' : `No wave counts on ${timeframe} yet`}
        instrument={instrument.key}
        levels={levels || null}
        onShowCounts={() => useUi.getState().toggleScenarios()}
        onDetails={openTop}
        onCount={() => setSheet('count')}
      />
    ),
  }

  const moves = summary?.timeframes
    .filter((t) => t.next_move)
    .map((t) => `${t.timeframe} ${t.next_move}`)
  return (
    <>
      {(Object.keys(slots) as PhoneRow[]).map((name) => {
        const slot = slots[name]
        return slot && rows[name] ? createPortal(rows[name], slot, name) : null
      })}
      <PhoneDetails
        at={sheet}
        onClose={() => setSheet(null)}
        instrument={instrument.key}
        warnings={warnings}
        notes={notes}
        nextMoves={moves?.length ? `Next move: ${moves.join(', ')}` : null}
        positions={here}
        risk={risk}
        riskFailed={riskFailed}
        elsewhere={elsewhere}
        road={live ? road : null}
        chosen={chosen}
        others={counted ? scenarios.shown.filter((s) => s !== chosen) : []}
        reached={reached}
        passed={passed}
        nextRelease={next ? `${RELEASE_SHORT[next.event]} ${whenText(next, releases.now)}` : null}
        replay={!live}
      />
    </>
  )
}
