import type { QueryClient } from '@tanstack/react-query'

import { PositionChip } from '@/features/account/chart/PositionChip'
import { PositionLayer } from '@/features/account/chart/PositionLayer'
import { ChartView } from '@/features/chart/ChartView'
import { PhoneNotes } from '@/features/chart/PhoneNotes'
import { ContextChip } from '@/features/context/chart/ContextChip'
import { gapKeys } from '@/features/gaps/api'
import { ChartMarketOverlays } from '@/features/gaps/chart/ChartMarketOverlays'
import { ChartModeButtons } from '@/features/mtf/ChartModeButtons'
import { ConflictChip } from '@/features/mtf/ConflictChip'
import { summaryKeys } from '@/features/mtf/summary'
import { pivotKeys } from '@/features/pivots/api'
import { ScenarioLayer } from '@/features/scenarios/chart/ScenarioLayer'
import { ScenarioPicker } from '@/features/scenarios/chart/ScenarioPicker'
import { useChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { ChartTrendBadge } from '@/features/trend/TrendBadge'
import { queryKeys } from '@/lib/queryKeys'
import { connected, position, seedAccount } from '@/test/accountFixtures'
import { ChartStory } from '@/test/ChartHarness'
import { candlesState, fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { chartGapFixtures, fixturePivots, gapPage, seedGapQueries } from '@/test/gapFixtures'
import { markedMarketContext } from '@/test/marketContextFixtures'
import { mtfSummary } from '@/test/mtfFixtures'
import { Providers } from '@/test/Providers'
import { dueSoonReleases } from '@/test/releaseFixtures'
import { fixtureScenarios, seedLastClose, seedScenarioQueries } from '@/test/scenarioFixtures'
import { seedTrend } from '@/test/trendFixtures'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

const BTC = instruments[0]!
const daily = fixtureBars({ count: 300, tf: '1d' })
const counts = fixtureScenarios({ bars: daily, tf: '1d' })
const gaps = chartGapFixtures({ bars: daily, tf: '1d', count: 8, fvgCount: 4 })
const close = daily.at(-1)!.close
const at = (f: number) => Math.round(close * f * 10) / 10

/** Five counts, a gap, a conflict, a crowded market, a release and an open position. */
function seed(client: QueryClient) {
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
      instrument: [BTC.key],
      kind: ['fvg'],
      tf: ['1d'],
      status: ['open', 'partial'],
      limit: 2000,
    }),
    gapPage(gaps.fvgs),
  )
  client.setQueryData(pivotKeys.level(BTC.key, '1d', 'medium'), fixturePivots(daily, '1d', 0.035))
  seedScenarioQueries(client, { instrument: BTC.key, tf: '1d', scenarios: counts })
  seedLastClose(client, { instrument: BTC.key, tf: '1d', bars: daily })
  client.setQueryData(summaryKeys.live(BTC.key, null, null), {
    asOf: null,
    summary: mtfSummary({ instrument: BTC.key, conflicts: 3 }),
  })
  client.setQueryData(queryKeys.marketContext, markedMarketContext)
  client.setQueryData(queryKeys.releases, dueSoonReleases)
  seedTrend(client)
  seedAccount(client, {
    account: connected(),
    positions: [
      position({
        instrument: BTC.key,
        entry_price: at(0.996),
        mark_price: close,
        liq_price: at(0.9),
        stop: at(0.97),
        take_profit: at(1.04),
        exits: [
          { kind: 'stop', price: at(0.97), qty: null, source: 'position' },
          { kind: 'take_profit', price: at(1.04), qty: null, source: 'position' },
        ],
      }),
    ],
  })
}

function Screen() {
  const scenarios = useChartScenarios(BTC.key, '1d', { enabled: true })
  return (
    <ChartStory
      candles={candlesState(daily)}
      feedStale
      legendExtra={[
        { owner: 'scenarios', node: <ScenarioPicker state={scenarios} decimals={1} /> },
        { owner: 'conflicts', node: <ConflictChip instrument={BTC.key} timeframe="1d" /> },
        { owner: 'positions', node: <PositionChip instrument={BTC} /> },
        { owner: 'context', node: <ContextChip instrument={BTC} /> },
        { owner: 'trend', node: <ChartTrendBadge instrument={BTC} /> },
        { owner: 'modes', node: <ChartModeButtons instrument={BTC.key} /> },
      ]}
      phoneNotes={(priceWarnings, reading, button) => (
        <PhoneNotes
          instrument={BTC}
          scenarios={scenarios}
          showScenarios
          priceWarnings={priceWarnings}
          reading={reading}
          button={button}
        />
      )}
      overlays={
        <>
          {scenarios.status === 'success' && (
            <ScenarioLayer
              shown={scenarios.shown}
              highlighted={scenarios.highlighted}
              total={scenarios.all.length}
            />
          )}
          <ChartMarketOverlays instrument={BTC} timeframe="1d" />
          <PositionLayer instrument={BTC} />
        </>
      }
    />
  )
}

const phoneSetup = () => {
  resetStores()
  useUi.setState({
    instrument: BTC.key,
    timeframe: '1d',
    layoutMode: 'phone',
    pivotSensitivity: 'medium',
  })
}

const meta = preview.meta({
  title: 'Chart/Phone',
  component: ChartView,
  parameters: { layout: 'fullscreen' },
  beforeEach: phoneSetup,
})

export const Crowded = meta.story({
  render: () => (
    <Providers seed={seed}>
      <Screen />
    </Providers>
  ),
})
