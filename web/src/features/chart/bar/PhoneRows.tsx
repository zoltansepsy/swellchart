/**
 * Everything around a phone's chart. A child of the chart, so that it reads the same candles and
 * levels; the rows are portalled into the places the screen gives them.
 */
import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useStore } from 'zustand'

import { sizeText } from '@/features/account/text'
import { useDrawnPositions } from '@/features/account/chart/useDrawn'
import { useAccountOutage } from '@/features/live/useAccountOutage'
import { invalidLevel, nextTarget, rankedName, targets } from '@/features/chart/bar/levels'
import { PhoneDetails } from '@/features/chart/bar/PhoneDetails'
import { FactsSkeleton, PhoneFacts, PhoneLine } from '@/features/chart/bar/PhoneFacts'
import { PhoneNotes } from '@/features/chart/bar/PhoneNotes'
import { PhonePeek } from '@/features/chart/bar/PhonePeek'
import { PhonePosition } from '@/features/chart/bar/PhonePosition'
import type { PhoneRow, PhoneSlots } from '@/features/chart/bar/rows'
import { usePriceStatus } from '@/features/chart/bar/useStatus'
import { useChart } from '@/features/chart/overlays/hooks'
import { useReleaseNow } from '@/features/context/api'
import { useContextWords } from '@/features/context/chart/useContextWords'
import { nextPerEvent, RELEASE_SHORT, whenText } from '@/features/context/releases'
import { baseSymbol } from '@/features/gaps/chart/markets'
import {
  instrumentName,
  staleInstruments,
  useInstruments,
} from '@/features/instruments/instruments'
import { useAnalysisSummary, usableAt } from '@/features/mtf/summary'
import { useShownRoadMap } from '@/features/roadmap/chart/useShownRoadMap'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { useReachedTargets } from '@/features/scenarios/chart/useReachedTargets'
import { likelihoodText } from '@/features/scenarios/format'
import { passedWarning, shortPhrase } from '@/features/scenarios/plain'
import { useWaveSupport } from '@/features/scenarios/waveSupport'
import { useTrendFilter } from '@/features/trend/api'
import { isFlat, limitText, utcDay } from '@/features/trend/text'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { formatClock } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'

export interface PhoneRowsProps {
  slots: PhoneSlots
  instrument: Instrument
  scenarios: ChartScenarios
  /** Older candles are loading or could not be loaded. */
  older?: string | null
  /** "Replay, up to 25 Dec 16:00". */
  replay?: string | null
  /** The candles are not there yet: the rows keep their height with nothing to read. */
  loading?: boolean
}

export function PhoneRows({
  slots,
  instrument,
  scenarios,
  older,
  replay = null,
  loading,
}: PhoneRowsProps) {
  const { controller, store, decimals, timeframe } = useChart()
  const [sheet, setSheet] = useState(false)
  // A count, a marker or the market sheet opened from here takes the sheet's place.
  const covered = useUi((s) => s.detailSheetOpen || s.marketSheetOpen)
  if (covered && sheet) setSheet(false)
  const showScenarios = useUi((s) => s.showScenarios)
  const showPositions = useUi((s) => s.showPositions)
  const showTrendFilter = useUi((s) => s.showTrendFilter)
  const close = useStore(store, (s) => s.latest?.bar.close ?? null)
  const instruments = useInstruments().data

  const live = !replay
  const market = `${instrumentName(instrument).split(' · ')[1] ?? instrumentName(instrument)}`
  const status = usePriceStatus(instrument, market, replay)

  const drawn = useDrawnPositions(true)
  const here = live ? (drawn?.positions.filter((p) => p.instrument === instrument.key) ?? []) : []
  const outage = useAccountOutage()

  const counted = showScenarios && scenarios.status === 'success'
  const chosen = counted ? scenarios.highlighted : null
  const reached = useReachedTargets(chosen)

  const summary = usableAt(
    useAnalysisSummary(instrument.key, {
      asOf: null,
      focus: null,
      focusTf: null,
      enabled: live,
    }).data,
    null,
  )
  const conflicts = showScenarios && summary ? summary.conflicts : []
  const context = useContextWords(instrument)
  const releases = useReleaseNow()
  const next = releases.data ? nextPerEvent(releases.data, releases.now)[0] : undefined
  const trend = useTrendFilter()
  const state =
    baseSymbol(instrument.symbol) === 'BTC' && showTrendFilter ? trend.data?.state : null
  const road = useShownRoadMap(instrument.key)

  // Worst first: old prices, the account, the candle lengths, the market, the calendar.
  const conflicting = [
    ...new Set(
      conflicts
        .filter((c) => c.higher_timeframe === timeframe || c.lower_timeframe === timeframe)
        .flatMap((c) => [c.higher_timeframe, c.lower_timeframe]),
    ),
  ]
  const passed =
    chosen && close !== null ? passedWarning(chosen, { price: close, closedAt: Infinity }) : null
  const others = staleInstruments(instruments).filter((i) => i.key !== instrument.key)
  const warnings = [
    ...(status.kind === 'stale'
      ? [`No new price since ${status.asOf?.slice(6) ?? 'a while'}, its alerts are paused`]
      : []),
    ...(status.kind === 'late' ? [`Prices arrive ${status.line.split(', ').at(-1)}`] : []),
    ...(status.kind === 'lost' ? ['Live updates are paused'] : []),
    ...(live
      ? [
          ...others.map(
            (i) =>
              `${instrumentName(i)}: no new price${i.last_bar_close ? ` since ${formatClock(i.last_bar_close)}` : ''}`,
          ),
          ...(outage ? ['Bybit account not read, position alerts paused'] : []),
          ...(here.length > 0 && !showPositions ? ['Your position is not drawn'] : []),
          ...(here.length > 0 && drawn?.asOf ? ['Your position was read long ago'] : []),
          ...(passed ? [passed] : []),
          ...(conflicting.length > 0 ? [`${conflicting.join(' and ')} point different ways`] : []),
          ...context.words,
          ...(context.calendar ? [context.calendar] : []),
          ...(state && trend.data?.stale ? [`Trend filter as of ${utcDay(state.known_at)}`] : []),
        ]
      : []),
  ]
  const elsewhere = drawn?.positions.find(
    (p) =>
      p.instrument !== instrument.key &&
      baseSymbol(p.instrument.split('@')[0]!) === baseSymbol(instrument.symbol),
  )
  const notes = live
    ? [
        ...(state
          ? [
              isFlat(state.size_limit)
                ? 'Trend filter: flat'
                : `Trend filter: up, size limit ${limitText(state.size_limit)}`,
            ]
          : []),
        ...(road.map ? [`Road map: ${road.map.name}`] : []),
        ...(elsewhere && showPositions && here.length === 0
          ? [`Bybit perpetual: ${elsewhere.side} ${sizeText(elsewhere.qty, elsewhere.symbol)}`]
          : []),
      ]
    : []

  const invalid = chosen ? invalidLevel(chosen, close, decimals) : null
  const targetList = chosen ? targets(chosen, reached, close, decimals) : []
  const levels = chosen && {
    invalid: invalid!,
    target: nextTarget(chosen, reached, close, decimals),
    rank: {
      name: rankedName(chosen.rank),
      value: likelihoodText(chosen.relative_confidence),
      note: '',
    },
  }

  // The candles first; the own stop, entry and nearest take profit where they fit.
  const own = here[0]
  const stop = own?.exits.find((e) => e.kind === 'stop')?.price ?? null
  const take = own?.exits.find((e) => e.kind === 'take_profit')?.price ?? null
  const wanted = `${stop}|${own?.entry_price ?? null}|${take}`
  useEffect(() => {
    controller.setPhoneScale(wanted.split('|').map((v) => (v === 'null' ? null : Number(v))))
    return () => controller.setPhoneScale(null)
  }, [controller, wanted])

  // A market the engine does not run on names no count at all.
  const unsupported = useWaveSupport(instrument.key).supported === false
  // App area under 700 px: the header and the tabs take 105 px of the screen.
  const low = useMediaQuery('(max-height: 804px)')
  useEffect(() => {
    controller.setCompactVolume(low)
    return () => controller.setCompactVolume(false)
  }, [controller, low])

  const rank = chosen?.rank
  const countName = unsupported
    ? ''
    : !showScenarios
      ? 'Wave counts'
      : scenarios.status === 'error'
        ? 'Wave counts'
        : rank && rank > 1
          ? `Wave count ${rank} of ${scenarios.all.length}`
          : 'Main wave count'
  const phrase = unsupported
    ? ''
    : !showScenarios
      ? 'switched off'
      : scenarios.status === 'error'
        ? 'not loaded'
        : chosen
          ? shortPhrase(chosen)
          : scenarios.status === 'success'
            ? `none on ${timeframe} yet`
            : ''

  const open = () => setSheet(true)
  const rows: Record<PhoneRow, React.ReactNode> = {
    line: <PhoneLine status={status} warnings={warnings} onOpen={open} />,
    facts: loading ? (
      <FactsSkeleton />
    ) : (
      <PhoneFacts
        status={status}
        older={older ?? null}
        countName={countName}
        countPhrase={phrase}
        onCount={open}
      />
    ),
    warnings: (
      <PhoneNotes
        warnings={warnings}
        notes={notes}
        old={status.kind === 'stale' || status.kind === 'lost'}
        onOpen={open}
      />
    ),
    lengths: null,
    position: <PhonePosition positions={here} marginMode={drawn?.marginMode ?? null} />,
    peek: loading ? (
      <FactsSkeleton />
    ) : (
      <PhonePeek
        scenarios={scenarios}
        enabled={showScenarios}
        timeframe={timeframe}
        instrument={instrument.key}
        levels={levels || null}
        onShowCounts={() => useUi.getState().toggleScenarios()}
        onDetails={open}
        onCount={open}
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
        open={sheet}
        onOpenChange={setSheet}
        instrument={instrument.key}
        warnings={warnings}
        notes={notes}
        nextMoves={moves?.length ? `Next move: ${moves.join(', ')}` : null}
        chosen={chosen}
        others={counted ? scenarios.shown.filter((s) => s !== chosen) : []}
        invalid={invalid}
        targets={targetList}
        nextRelease={next ? `${RELEASE_SHORT[next.event]} ${whenText(next, releases.now)}` : null}
        replay={!live}
      />
    </>
  )
}
