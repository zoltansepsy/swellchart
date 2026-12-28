/** The screen with the real rows: what it hands them, such as the price stream's state. */
import { render, screen } from '@testing-library/react'
import { useState, type ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ChartScreen } from '@/features/chart/ChartScreen'
import { createChartStore } from '@/features/chart/chartStore'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { createRegistry } from '@/features/chart/overlays/registry'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'
import { unlisted } from '@/test/helpHints'

vi.mock('@/features/chart/useCandles', () => ({
  useCandles: () => ({
    status: 'success',
    history: [],
    loadingOlder: false,
    olderError: null,
    refreshRecent: () => undefined,
  }),
}))
vi.mock('@/features/prices/useLiveCandles', () => ({
  useLiveCandles: () => ({ status: 'reconnecting' }),
}))
vi.mock('@/features/scenarios/chart/useChartScenarios', () => ({
  useChartScenarios: () => ({ status: 'pending', all: [], shown: [], top: [], highlighted: null }),
}))
vi.mock('@/features/chart/ChartView', () => ({
  ChartView: function Chart({ overlays }: { overlays?: ReactNode }) {
    const [value] = useState(
      () =>
        ({
          controller: {
            setPhoneScale: () => {},
            setCompactVolume: () => {},
            setFoldedIndicators: () => {},
          },
          store: createChartStore(),
          decimals: 1,
          timeframe: '1d',
          readoutSlots: createRegistry(),
        }) as unknown as ChartContextValue,
    )
    return <ChartContext.Provider value={value}>{overlays}</ChartContext.Provider>
  },
}))
vi.mock('@/features/scenarios/chart/ScenarioLayer', () => ({ ScenarioLayer: () => null }))
vi.mock('@/features/chart/bar/DesktopRows', () => ({ DesktopRows: () => null }))
vi.mock('@/features/context/chart/ReleaseLayer', () => ({ ReleaseLayer: () => null }))
vi.mock('@/features/news/chart/NewsLayer', () => ({ NewsLayer: () => null }))
vi.mock('@/features/news/moves/chart/MovesLayer', () => ({ MovesLayer: () => null }))
vi.mock('@/features/gaps/chart/ChartMarketOverlays', () => ({ ChartMarketOverlays: () => null }))
vi.mock('@/features/roadmap/chart/RoadMapLayer', () => ({ RoadMapLayer: () => null }))
vi.mock('@/features/trend/chart/TrendStripLayer', () => ({ TrendStripLayer: () => null }))
vi.mock('@/features/account/chart/PositionLayer', () => ({ PositionLayer: () => null }))
vi.mock('@/features/plans/chart/PlanLayer', () => ({ PlanLayer: () => null }))

beforeEach(() => {
  resetStores()
  useUi.setState({ instrument: 'BTCUSDT@binance-spot', timeframe: '1d', layoutMode: 'phone' })
})

describe('ChartScreen on a phone', () => {
  it('says in the price row that the price stream is reconnecting', async () => {
    render(
      <Providers path="/chart">
        <ChartScreen />
      </Providers>,
    )
    expect(await screen.findByText('Reconnecting…')).toBeVisible()
  })

  it('lists every word it has a hint for in the help panel', async () => {
    render(
      <Providers path="/chart">
        <ChartScreen />
      </Providers>,
    )
    await screen.findByText('Reconnecting…')
    expect(unlisted('chart')).toEqual([])
  })
})
