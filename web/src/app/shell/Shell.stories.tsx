import type { ComponentProps } from 'react'

import { LayerList } from '@/features/chart/layers/LayerList'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { seedPlanQueries } from '@/test/planFixtures'
import { withSelectedScenario } from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'
import { BottomDrawer } from './BottomDrawer'
import { Inspector } from './Inspector'
import { MarketPanel } from './MarketPanel'
import { DetailSheet, MarketSheet } from './PhoneSheets'
import { HeaderNav, NavRail, TabBar } from './ScreenNav'
import { SelectionDetails } from './SelectionDetails'
import { ShellHeader } from './ShellHeader'
import { SidePanel } from './SidePanel'
import { TimeframePicker } from './TimeframePicker'

/** Each shell piece alone, on the app's own surfaces. The whole frame is in Shell/Layout. */
const base = () => {
  resetStores()
  useUi.setState({ instrument: 'BTCUSDT@binance-spot' })
}

function Frame({
  children,
  className,
  seed,
}: {
  children: React.ReactNode
  className?: string
  seed?: ComponentProps<typeof Providers>['seed']
}) {
  return (
    <Providers seed={seed}>
      <div className={className ?? 'relative h-96 overflow-hidden rounded-lg border bg-background'}>
        {children}
      </div>
    </Providers>
  )
}

const meta = preview.meta({ title: 'Shell/Pieces', beforeEach: base })

export const HeaderDesktop = meta.story({
  tags: ['desktop-only'],
  render: () => (
    <Frame className="min-w-[1100px]">
      <ShellHeader mode="desktop" />
    </Frame>
  ),
})
export const HeaderTablet = meta.story({
  tags: ['desktop-only'],
  render: () => (
    <Frame>
      <ShellHeader mode="tablet" />
    </Frame>
  ),
})
export const HeaderPhone = meta.story({
  // A phone's whole width: with the story's usual margin it is narrower than any phone.
  parameters: { layout: 'fullscreen' },
  render: () => (
    <Frame>
      <ShellHeader mode="phone" />
    </Frame>
  ),
})

export const ScreenNavHeader = meta.story({
  render: () => (
    <Frame className="p-2">
      <HeaderNav />
    </Frame>
  ),
})
export const ScreenNavRail = meta.story({
  render: () => (
    <Frame className="h-96 w-14">
      <NavRail />
    </Frame>
  ),
})
export const ScreenNavTabBar = meta.story({
  render: () => (
    <Frame className="w-96">
      <TabBar />
    </Frame>
  ),
})

export const Market = meta.story({
  render: () => (
    <Frame className="w-56 rounded-lg border bg-card">
      <MarketPanel />
    </Frame>
  ),
})
export const TimeframesHorizontal = meta.story({
  render: () => (
    <Frame className="p-2">
      <TimeframePicker />
    </Frame>
  ),
})
export const TimeframesVertical = meta.story({
  render: () => (
    <Frame className="w-40 p-2">
      <TimeframePicker orientation="vertical" />
    </Frame>
  ),
})
export const Layers = meta.story({
  render: () => (
    <Frame className="w-80 p-2">
      <LayerList />
    </Frame>
  ),
})

export const InspectorEmpty = meta.story({
  beforeEach: () => {
    base()
    useUi.setState({ inspectorOpen: true })
  },
  render: () => (
    <Frame>
      <Inspector />
    </Frame>
  ),
})
export const InspectorScenario = meta.story({
  beforeEach: () => {
    base()
    useUi.getState().select({ kind: 'scenario', id: 'scn-1' })
  },
  render: () => (
    <Frame seed={withSelectedScenario()}>
      <Inspector />
    </Frame>
  ),
})

export const DrawerGaps = meta.story({
  tags: ['desktop-only'],
  beforeEach: () => {
    base()
    useUi.getState().setDrawerTab('gaps')
  },
  render: () => (
    <Frame>
      <BottomDrawer />
    </Frame>
  ),
})
export const DrawerPlans = meta.story({
  tags: ['desktop-only'],
  beforeEach: () => {
    base()
    useUi.getState().setDrawerTab('plans')
  },
  render: () => (
    <Frame seed={seedPlanQueries}>
      <BottomDrawer />
    </Frame>
  ),
})

export const SidePanelWatchlist = meta.story({
  beforeEach: () => {
    base()
    useUi.getState().setSidePanel('watchlist')
  },
  render: () => (
    <Frame>
      <SidePanel />
    </Frame>
  ),
})
export const SidePanelDetails = meta.story({
  beforeEach: () => {
    base()
    useUi.getState().setLayoutMode('tablet')
    useUi.getState().select({ kind: 'gap', id: 'gap-1' })
  },
  render: () => (
    <Frame>
      <SidePanel />
    </Frame>
  ),
})

export const SheetDetail = meta.story({
  beforeEach: () => {
    base()
    useUi.getState().setLayoutMode('phone')
    useUi.getState().select({ kind: 'plan', id: '101' })
  },
  render: () => (
    <Frame seed={seedPlanQueries}>
      <DetailSheet />
    </Frame>
  ),
})
export const SheetMarket = meta.story({
  beforeEach: () => {
    base()
    useUi.getState().setMarketSheetOpen(true)
  },
  render: () => (
    <Frame>
      <MarketSheet />
    </Frame>
  ),
})

export const SelectionNone = meta.story({
  render: () => (
    <Frame className="w-80 rounded-lg border bg-card">
      <SelectionDetails />
    </Frame>
  ),
})
