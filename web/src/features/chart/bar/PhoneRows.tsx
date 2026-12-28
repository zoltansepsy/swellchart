/**
 * Everything around a phone's chart. A child of the chart, so that it reads the same candles and
 * levels; the rows are portalled into the places the screen gives them.
 */
import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useStore } from 'zustand'

import { PhoneDetails, type DetailsAt } from '@/features/chart/bar/PhoneDetails'
import { FactsSkeleton, PhoneFacts, PhoneLine } from '@/features/chart/bar/PhoneFacts'
import { PhoneNotes } from '@/features/chart/bar/PhoneNotes'
import { PhonePeek } from '@/features/chart/bar/PhonePeek'
import { PhonePosition } from '@/features/chart/bar/PhonePosition'
import type { PhoneRow, PhoneSlots } from '@/features/chart/bar/rows'
import { useChartFacts, type ChartFactsProps } from '@/features/chart/bar/useChartFacts'
import { useChart } from '@/features/chart/overlays/hooks'
import { RELEASE_SHORT, whenText } from '@/features/context/releases'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { useUi } from '@/stores/ui'

export interface PhoneRowsProps extends ChartFactsProps {
  slots: PhoneSlots
  /** Older candles are loading or could not be loaded. */
  older?: string | null
  /** Asks for a failed older page again. */
  onRetryOlder?: () => void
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

export function PhoneRows(props: PhoneRowsProps) {
  const { slots, instrument, scenarios, older, onRetryOlder, loading } = props
  const { controller, timeframe } = useChart()
  const [sheet, setSheet] = useState<DetailsAt | null>(null)
  // A count, a marker or the market sheet opened from here takes the sheet's place.
  const covered = useUi((s) => s.detailSheetOpen || s.marketSheetOpen)
  if (covered && sheet) setSheet(null)
  const {
    status,
    live,
    reconnectingLong,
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
    releases,
    next,
    road,
    warnings,
    notes,
    levels,
    countName,
    phrase,
    notAnalysed,
    showScenarios,
  } = useChartFacts(props, { risk: true })
  const texts = warnings.map((w) => w.text)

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
            onRetryOlder={onRetryOlder}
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
