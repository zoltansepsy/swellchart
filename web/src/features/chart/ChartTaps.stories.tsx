import type { UTCTimestamp } from 'lightweight-charts'
import { useEffect, type ReactNode } from 'react'

import { PositionLayer } from '@/features/account/chart/PositionLayer'
import { ChartView } from '@/features/chart/ChartView'
import type { Bar } from '@/features/chart/candles'
import { useChart } from '@/features/chart/overlays/hooks'
import { CME_LOOK } from '@/features/gaps/chart/GapBandPrimitive'
import { GapBandsLayer } from '@/features/gaps/chart/GapBandsLayer'
import { cmeBands } from '@/features/gaps/chart/model'
import { PlanLayer } from '@/features/plans/chart/PlanLayer'
import { ScenarioLayer } from '@/features/scenarios/chart/ScenarioLayer'
import { useUi } from '@/stores/ui'
import { connected, position, seedAccount } from '@/test/accountFixtures'
import { ChartStory } from '@/test/ChartHarness'
import { PhoneChartStory } from '@/test/PhoneChartStory'
import { candlesState, fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { fixtureGap } from '@/test/gapFixtures'
import { planFromBars, seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { fixtureScenarios, seedLastClose } from '@/test/scenarioFixtures'
import preview from '../../../.storybook/preview'

/** For `visual/taps.spec.ts`, which taps these with real touches. No screenshots are taken. */

const PERP = instruments[1]!
const hourly = fixtureBars({ count: 300, tf: '1h', volatility: 0.004 })
const plan = planFromBars(hourly, '1h')
const close = hourly.at(-1)!.close
const entry = plan.entry.price.perp
const daily = fixtureBars({ count: 300, tf: '1d' })
const scenarios = fixtureScenarios({ bars: daily, tf: '1d' })

declare global {
  interface Window {
    /** Page coordinates of a price at a time (seconds), on the chart as it is now. */
    __pointAt?: (time: number, price: number) => { x: number; y: number } | null
    /** The middle of a pane, in page coordinates. */
    __paneCentre?: (pane: number) => { x: number; y: number }
    __tapData?: Record<string, { time: number; price: number; above?: boolean; opens?: string }>
  }
}

function Probe({
  data,
  barSpacing,
}: {
  data: NonNullable<Window['__tapData']>
  /** Narrower bars, where the shape to tap is further back than a phone shows. */
  barSpacing?: number
}) {
  const { chart, candles, timeToX } = useChart()
  useEffect(() => {
    if (barSpacing) chart.timeScale().applyOptions({ barSpacing })
    window.__tapData = data
    window.__pointAt = (time, price) => {
      const x = timeToX(time as UTCTimestamp)
      const y = candles.priceToCoordinate(price)
      if (x === null || y === null) return null
      const box = chart.chartElement().getBoundingClientRect()
      return { x: box.left + x, y: box.top + y }
    }
    window.__paneCentre = (pane) => {
      const box = chart.panes()[pane]!.getHTMLElement()!.getBoundingClientRect()
      return { x: box.left + box.width / 2, y: box.top + box.height / 2 }
    }
    return () => {
      delete window.__paneCentre
      delete window.__tapData
      delete window.__pointAt
    }
  }, [chart, candles, timeToX, data, barSpacing])
  return null
}

/** What a tap opened, as on a phone: the details sheet of the selection. */
/** `at`: where it covers nothing of the story. */
function Opened({ at = 'top-0 right-1/3' }: { at?: string }) {
  const open = useUi((s) => s.detailSheetOpen)
  const selection = useUi((s) => s.selection)
  return (
    <button
      type="button"
      data-testid="opened"
      className={`fixed z-30 rounded-md border bg-popover px-2 py-1 text-xs ${at}`}
      onClick={() => useUi.getState().setDetailSheetOpen(false)}
    >
      {open && selection ? `${selection.kind}:${selection.id}` : 'closed'}
    </button>
  )
}

function gapBand(low: number, high: number, from: Bar) {
  const gap = fixtureGap({
    id: 7,
    zone_low: low,
    zone_high: high,
    fill_target: low,
    spot_equivalent: null,
    formed_at: new Date(from.time * 1000).toISOString(),
  })
  return {
    bands: cmeBands([gap], { tf: '1h', approximate: false, decimals: 1 }),
    gaps: new Map([[gap.id, gap]]),
  }
}

function Gap({ band }: { band: ReturnType<typeof gapBand> }) {
  return <GapBandsLayer owner="gaps" look={CME_LOOK} {...band} primary={false} summary={null} />
}

function Hourly({ children }: { children: ReactNode }) {
  return (
    <Providers
      seed={(c) => {
        seedPlanQueries(c, { plans: [plan] })
        // Only the stop is in view: it lies exactly on the plan's.
        seedAccount(c, {
          account: connected(),
          positions: [
            position({
              entry_price: close * 1.5,
              mark_price: close,
              liq_price: close * 0.5,
              stop: plan.stop.price.perp,
              take_profit: null,
              exits: [{ kind: 'stop', price: plan.stop.price.perp, qty: null, source: 'position' }],
            }),
          ],
        })
      }}
    >
      <PhoneChartStory
        instrument={PERP}
        timeframe="1h"
        candles={candlesState(hourly)}
        overlays={children}
      />
      <Opened />
    </Providers>
  )
}

/** A time near the newest bar, inside every shape of these stories. */
const recent = hourly.at(-10)!.time

// A phone's scale keeps the candles large: what is tapped here lies within its view.
const aboveBand = gapBand(close * 1.0035, close * 1.0065, hourly.at(-40)!)
const underEntry = gapBand(entry * 0.997, entry * 1.003, hourly.at(-40)!)

function start(planShown: boolean, timeframe: '1h' | '1d' = '1h') {
  return () => {
    resetStores()
    useUi.setState({
      instrument: PERP.key,
      timeframe,
      layoutMode: 'phone',
      selection: planShown ? { kind: 'plan', id: String(plan.id) } : null,
    })
  }
}

const meta = preview.meta({
  title: 'Chart/Taps',
  component: ChartView,
  tags: ['phone-only'],
  parameters: { layout: 'fullscreen' },
})

/** A plan's lines and, apart from them, a gap band. */
export const PlanAndGap = meta.story({
  beforeEach: start(true),
  render: () => (
    <Hourly>
      <Gap band={aboveBand} />
      <PlanLayer instrument={PERP} />
      <Probe
        data={{
          entry: { time: recent, price: entry },
          gap: { time: recent, price: close * 1.005 },
          empty: { time: recent, price: close * 0.979 },
        }}
      />
    </Hourly>
  ),
})

/** A gap band under the plan's entry line, and a position's stop on the plan's stop. */
export const Stacked = meta.story({
  beforeEach: start(true),
  render: () => (
    <Hourly>
      <Gap band={underEntry} />
      <PositionLayer instrument={PERP} />
      <PlanLayer instrument={PERP} />
      <Probe
        data={{
          entry: { time: recent, price: entry },
          stop: { time: recent, price: plan.stop.price.perp },
          // Above the price: the stop's card lies over the chart under the plan's entry.
          empty: { time: recent, price: close * 1.005 },
        }}
      />
    </Hourly>
  ),
})

/** The highlighted count's newest wave label that is not at the live end. */
const wave = scenarios[0]!.waves.at(-2)!
const label = {
  time: Date.parse(wave.end.ts!) / 1000,
  price: wave.end.price!,
  above: wave.end.price! > wave.start.price!,
  opens: `scenario:${scenarios[0]!.scenario_id}`,
}

export const Waves = meta.story({
  beforeEach: start(false, '1d'),
  render: () => (
    <Providers seed={(c) => seedLastClose(c, { instrument: PERP.key, tf: '1d', bars: daily })}>
      {/* No legend, as on a phone, but not on the phone's scale: the label stays in its place. */}
      <ChartStory
        bare
        instrument={PERP}
        timeframe="1d"
        candles={candlesState(daily)}
        overlays={
          <>
            <ScenarioLayer shown={scenarios.slice(0, 5)} highlighted={scenarios[0]!} />
            <Probe data={{ label }} barSpacing={4} />
          </>
        }
      />
      <Opened at="right-0 bottom-0" />
    </Providers>
  ),
})
