import type { QueryClient } from '@tanstack/react-query'

import { ShellLayout } from '@/app/shell/ShellLayout'
import { PositionLayer } from '@/features/account/chart/PositionLayer'
import { PhoneLayout } from '@/features/chart/bar/PhoneLayout'
import { PhoneRows } from '@/features/chart/bar/PhoneRows'
import { ChartView } from '@/features/chart/ChartView'
import type { CandlesState } from '@/features/chart/useCandles'
import { gapKeys } from '@/features/gaps/api'
import { ChartMarketOverlays } from '@/features/gaps/chart/ChartMarketOverlays'
import { summaryKeys } from '@/features/mtf/summary'
import { pivotKeys } from '@/features/pivots/api'
import { planKeys } from '@/features/plans/api'
import type { LiveStatus } from '@/features/prices/useLiveCandles'
import { ScenarioLayer } from '@/features/scenarios/chart/ScenarioLayer'
import { useChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { settingsKeys } from '@/features/settings/queries'
import type { Instrument } from '@/lib/market'
import { queryKeys } from '@/lib/queryKeys'
import { useLive } from '@/stores/live'
import { useUi } from '@/stores/ui'
import { connected, position, seedAccount } from '@/test/accountFixtures'
import { candlesState, fixtureBars } from '@/test/candles'
import { ChartStory } from '@/test/ChartHarness'
import { instruments, resetStores, withDelay, withStale } from '@/test/fixtures'
import { chartGapFixtures, fixturePivots, gapPage, seedGapQueries } from '@/test/gapFixtures'
import { markedMarketContext } from '@/test/marketContextFixtures'
import { mtfSummary } from '@/test/mtfFixtures'
import { fixturePortfolio } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { dueSoonReleases } from '@/test/releaseFixtures'
import { fixtureScenarios, seedLastClose, seedScenarioQueries } from '@/test/scenarioFixtures'
import { seedTrend } from '@/test/trendFixtures'
import preview from '../../../../.storybook/preview'

const BTC = instruments[0]!
const BYBIT = instruments[1]!
const CME = instruments[3]!
const ES = instruments[5]!
const daily = fixtureBars({ count: 300, tf: '1d' })
const counts = fixtureScenarios({ bars: daily, tf: '1d' })
const gaps = chartGapFixtures({ bars: daily, tf: '1d', count: 8, fvgCount: 4 })
const close = daily.at(-1)!.close
const at = (f: number) => Math.round(close * f * 10) / 10

/** Five counts, a gap, a conflict, a crowded market, a release and an open position. */
function seed(
  client: QueryClient,
  market: Instrument = BTC,
  held: Instrument = market,
  /** A short on top of the long, as hedge mode allows. */
  hedged = false,
) {
  seedGapQueries(client)
  client.setQueryData(
    gapKeys.list({
      instrument: ['BTC@cme-continuous'],
      kind: ['cme_session', 'maintenance'],
      tier: ['primary'],
      hidden: 'visible',
      limit: 2000,
    }),
    gapPage(gaps.cme),
  )
  client.setQueryData(
    gapKeys.list({
      instrument: [market.key],
      kind: ['fvg'],
      tf: ['1d'],
      status: ['open', 'partial'],
      limit: 2000,
    }),
    gapPage(gaps.fvgs),
  )
  client.setQueryData(
    pivotKeys.level(market.key, '1d', 'medium'),
    fixturePivots(daily, '1d', 0.035),
  )
  seedScenarioQueries(client, { instrument: market.key, tf: '1d', scenarios: counts })
  seedLastClose(client, { instrument: market.key, tf: '1d', bars: daily })
  client.setQueryData(summaryKeys.live(market.key, null, null), {
    asOf: null,
    summary: mtfSummary({ instrument: market.key, conflicts: 3 }),
  })
  client.setQueryData(queryKeys.marketContext, markedMarketContext)
  client.setQueryData(queryKeys.releases, dueSoonReleases)
  seedTrend(client)
  const long = position({
    instrument: held.key,
    position_idx: hedged ? 1 : 0,
    entry_price: at(0.996),
    mark_price: close,
    liq_price: at(0.9),
    stop: at(0.97),
    take_profit: at(1.04),
    exits: [
      { kind: 'stop', price: at(0.97), qty: null, source: 'position' },
      { kind: 'take_profit', price: at(1.04), qty: null, source: 'position' },
    ],
  })
  const positions = hedged
    ? [
        long,
        position({
          instrument: held.key,
          position_idx: 2,
          side: 'short',
          qty: 0.05,
          entry_price: at(1.012),
          mark_price: close,
          liq_price: at(1.11),
          stop: null,
          exits: [],
          trailing_stop: at(0.01),
        }),
      ]
    : [long]
  seedAccount(client, { account: connected(), positions })
  client.setQueryData(planKeys.list({ limit: 1 }), {
    plans: [],
    portfolio: {
      ...fixturePortfolio(),
      positions: positions.map((p, i) => ({
        symbol: p.symbol,
        instrument: p.instrument,
        position_idx: p.position_idx,
        side: p.side,
        qty: p.qty,
        risk_usd: i === 0 ? 390 : null,
        basis: i === 0 ? 'stop' : 'unlimited',
      })),
    },
  })
}

interface ScreenProps {
  instrument?: Instrument
  candles?: CandlesState
  status?: LiveStatus
  landscape?: boolean
  /** The height of the screen, or what the app's own frame leaves. */
  className?: string
}

function Screen({
  instrument = BTC,
  candles = candlesState(daily),
  status,
  landscape,
  className = 'h-dvh',
}: ScreenProps) {
  const enabled = useUi((s) => s.showScenarios)
  const scenarios = useChartScenarios(instrument.key, '1d', { enabled })
  return (
    <div className={className}>
      <PhoneLayout
        instrument={instrument.key}
        landscape={landscape}
        chart={(slots) => (
          <ChartStory
            instrument={instrument}
            candles={candles}
            status={status}
            bare
            fill
            overlays={
              <>
                {enabled && scenarios.status === 'success' && (
                  <ScenarioLayer
                    shown={scenarios.shown}
                    highlighted={scenarios.highlighted}
                    total={scenarios.all.length}
                    hidePassed
                  />
                )}
                <ChartMarketOverlays instrument={instrument} timeframe="1d" />
                <PositionLayer instrument={instrument} />
                <PhoneRows
                  slots={slots}
                  instrument={instrument}
                  scenarios={scenarios}
                  stream={status ?? 'live'}
                  loading={candles.status === 'pending'}
                />
              </>
            }
          />
        )}
      />
    </div>
  )
}

const screen = (props: ScreenProps = {}, data: (client: QueryClient) => void = seed) => (
  <Providers seed={data}>
    <Screen {...props} />
  </Providers>
)

/** Inside the app's real header and tab bar. */
const inApp = (data: (client: QueryClient) => void) => (
  <Providers seed={data} screens={[{ path: 'chart', element: <Screen className="h-full" /> }]}>
    <ShellLayout layout={{ mode: 'phone', fullscreenChart: false }} />
  </Providers>
)

const meta = preview.meta({
  title: 'Chart/Phone',
  component: ChartView,
  // A phone layout in a wide window does not exist: the text check looks at 390 px only.
  tags: ['phone-only'],
  parameters: { layout: 'fullscreen' },
  beforeEach: () => {
    resetStores()
    useLive.setState({ disconnectedSince: null })
    useUi.setState({
      instrument: BTC.key,
      timeframe: '1d',
      layoutMode: 'phone',
      pivotSensitivity: 'medium',
    })
  },
})

export const Crowded = meta.story({ render: () => screen() })
export const Landscape = meta.story({
  // A turned phone: its line is cut at 390 px, and there is no phone in a 1440 px window, so the
  // text check looks at neither. The picture at 844 x 390 shows it (`chart.spec.ts`).
  tags: ['desktop-only'],
  render: () => screen({ landscape: true }),
})
export const Loading = meta.story({
  render: () => screen({ candles: candlesState([], { status: 'pending' }) }),
})
export const CandlesFailed = meta.story({
  render: () =>
    screen({ candles: candlesState([], { status: 'error', error: new Error('Server error') }) }),
})
export const NoCandles = meta.story({ render: () => screen({ candles: candlesState([]) }) })
export const NoNewPrice = meta.story({
  render: () => screen({ instrument: withStale([BTC.key])[0]! }),
})
export const ArrivesLate = meta.story({
  render: () =>
    screen({ instrument: withDelay([CME.key])[3]! }, (client) => seed(client, CME, BYBIT)),
})
export const ConnectionLost = meta.story({
  beforeEach: () => {
    useLive.setState({ disconnectedSince: Date.now() - 60_000 })
  },
  render: () => screen({ status: 'reconnecting' }),
})
export const NoCountsOnLength = meta.story({
  render: () =>
    screen({}, (client) => {
      seed(client)
      seedScenarioQueries(client, { instrument: BTC.key, tf: '1d', scenarios: [] })
    }),
})
export const MarketWithoutCounts = meta.story({
  render: () =>
    screen({ instrument: ES }, (client) => {
      seed(client, ES, BYBIT)
      seedScenarioQueries(client, { instrument: ES.key, tf: '1d', scenarios: [] })
      client.setQueryData(settingsKeys.analysis, { waves: { instruments: [BTC.key] } })
    }),
})
export const CountsSwitchedOff = meta.story({
  beforeEach: () => {
    useUi.setState({ showScenarios: false })
  },
  render: () => screen(),
})
export const InApp = meta.story({ render: () => inApp(seed) })
export const TwoPositions = meta.story({
  beforeEach: () => {
    useUi.setState({ panes: { volume: true, rsi: true, macd: true } })
  },
  render: () => inApp((client) => seed(client, BTC, BTC, true)),
})
