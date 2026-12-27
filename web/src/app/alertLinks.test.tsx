import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { AppShell } from '@/app/AppShell'
import { appScreens } from '@/app/router'
import { gapKeys } from '@/features/gaps/api'
import { useGapNotice } from '@/features/gaps/notice'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { scenarioDetailPath, scenarioKeys } from '@/features/scenarios/api'
import { useUi } from '@/stores/ui'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { fixtureGap, gapPage, seedGapQueries } from '@/test/gapFixtures'
import { seedNews, seedPanelNews } from '@/test/newsFixtures'
import { seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { fixtureSelected, seedScenarioQueries } from '@/test/scenarioFixtures'

// The Realtime channel is covered by features/live/realtime.test.ts.
vi.mock('@/features/live/useRealtimeEvents', () => ({ useRealtimeEvents: () => {} }))

// Loaded here first: on a busy machine the first load takes more than a query's one second.
beforeAll(() =>
  Promise.all([
    import('@/features/chart/ChartScreen'),
    import('@/features/gaps/GapsScreen'),
    import('@/features/scenarios/ScenariosScreen'),
  ]),
)

beforeEach(() => {
  resetStores()
  useGapNotice.getState().set(null)
  useWholeCount.getState().clear()
  useUi.setState({ instrument: 'BTCUSDT@binance-spot', timeframe: '4h' })
})
afterEach(() => vi.unstubAllGlobals())

const count = fixtureSelected()
const perp = 'BTCUSDT@bybit-perp'

function open(path: string) {
  render(
    <Providers
      path={path}
      screens={appScreens}
      seed={(client) => {
        seedGapQueries(client)
        client.setQueryData(gapKeys.one('7'), fixtureGap({ id: 7 }))
        seedPlanQueries(client, { plans: [] })
        seedNews(client)
        seedPanelNews(client)
        const linked = {
          ...count.scenario,
          scenario_id: 'scn-1',
          instrument: perp,
          timeframe: '1d' as const,
        }
        seedScenarioQueries(client, { instrument: perp, tf: '1d', scenarios: [linked] })
        client.setQueryData(scenarioKeys.detail('scn-1'), { ...count, scenario: linked })
      }}
    >
      <AppShell />
    </Providers>,
  )
}

describe('a gap alert link', () => {
  it("opens the gap, on its market's chart settings", async () => {
    fakeApi({})
    open('/gaps?gap=7')
    await vi.waitFor(() => expect(useUi.getState().selection).toEqual({ kind: 'gap', id: '7' }))
    expect(useUi.getState().instrument).toBe('BTC@cme-continuous')
    expect(useUi.getState().showGaps).toBe(true)
    expect(useUi.getState().inspectorOpen).toBe(true)
  })

  it('says so when the gap is gone', async () => {
    fakeApi({ 'GET /gaps?id=999999&hidden=all&source=all': [200, gapPage([])] })
    open('/gaps?gap=999999')
    expect(await screen.findByText('This gap is no longer in the ledger')).toBeInTheDocument()
  })
})

describe('a wave count alert link', () => {
  it('opens the count on its market and timeframe', async () => {
    fakeApi({})
    open('/scenarios?scenario=scn-1')
    await vi.waitFor(() =>
      expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: 'scn-1' }),
    )
    expect(useUi.getState().instrument).toBe(perp)
    expect(useUi.getState().timeframe).toBe('1d')
  })

  it('leads on to the same view as "Show on chart" anywhere else', async () => {
    fakeApi({})
    open('/scenarios?scenario=scn-1')
    await userEvent.click((await screen.findAllByRole('button', { name: 'Show on chart' }))[0]!)
    expect(useWholeCount.getState().request?.scenario.scenario_id).toBe('scn-1')
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: 'scn-1' })
    expect(useUi.getState().instrument).toBe(perp)
    expect(useUi.getState().timeframe).toBe('1d')
    expect(useUi.getState().showScenarios).toBe(true)
  })

  it('says so when the count is gone', async () => {
    fakeApi({ [`GET ${scenarioDetailPath('gone')}`]: [404, { detail: 'not found' }] })
    open('/scenarios?scenario=gone')
    expect(await screen.findByText('This count was not found')).toBeInTheDocument()
  })
})

describe('a market alert link', () => {
  it('shows the market', async () => {
    fakeApi({})
    open(`/chart?instrument=${encodeURIComponent(perp)}`)
    await vi.waitFor(() => expect(useUi.getState().instrument).toBe(perp))
    expect(useGapNotice.getState().text).toBeNull()
  })

  it('says so when the market is not watched any more', async () => {
    fakeApi({})
    open('/chart?instrument=GONE%40x-spot')
    await vi.waitFor(() =>
      expect(useGapNotice.getState().text).toBe('The market of this link is not watched any more.'),
    )
    expect(useUi.getState().instrument).toBe('BTCUSDT@binance-spot')
  })
})
