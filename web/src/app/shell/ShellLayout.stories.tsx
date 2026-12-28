import type { QueryClient } from '@tanstack/react-query'
import { type ReactNode } from 'react'

import type { Layout } from '@/app/layout'
import { events, resetStores, withStale } from '@/test/fixtures'
import { seedGapQueries } from '@/test/gapFixtures'
import { Providers } from '@/test/Providers'
import { seedPlanQueries } from '@/test/planFixtures'
import { withSelectedScenario } from '@/test/scenarioFixtures'
import { standInScreens } from '@/test/StandIns'
import { fixtureMessage, fixtureReply, seedCopilot } from '@/test/copilotFixtures'
import { useCopilot } from '@/stores/copilot'
import { useLive } from '@/stores/live'
import { useUi } from '@/stores/ui'
import type { Instrument } from '@/lib/market'
import preview from '../../../.storybook/preview'
import { ShellLayout } from './ShellLayout'

const DESKTOP: Layout = { mode: 'desktop', fullscreenChart: false }
const TABLET: Layout = { mode: 'tablet', fullscreenChart: false }
const PHONE: Layout = { mode: 'phone', fullscreenChart: false }
const LANDSCAPE: Layout = { mode: 'phone', fullscreenChart: true }

/** A fresh app with BTCUSDT on the daily chart and a few events. Extra state goes in `more`. */
function seed(more?: () => void) {
  return () => {
    resetStores()
    useUi.setState({ instrument: 'BTCUSDT@binance-spot', timeframe: '1d' })
    useLive.getState().setConnection('live')
    for (const row of events.slice(0, 3)) useLive.getState().receive(row)
    useLive.getState().markRead()
    useLive.getState().receive({ ...events[2]!, id: 10 })
    more?.()
  }
}

function Shell({
  layout,
  instruments,
  seed: seedQueries,
  children,
}: {
  layout: Layout
  instruments?: Instrument[]
  /** Seeds more queries, e.g. the gap ledger the drawer shows. */
  seed?: (client: QueryClient) => void
  children?: ReactNode
}) {
  return (
    <Providers screens={standInScreens} instruments={instruments} seed={seedQueries}>
      <ShellLayout layout={layout} />
      {children}
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Shell/Layout',
  component: ShellLayout,
  parameters: { layout: 'fullscreen' },
  beforeEach: seed(),
})

/** The copilot open on a conversation, in the given layout. */
function copilot(layout: Layout) {
  return {
    beforeEach: seed(() => {
      useUi.getState().setLayoutMode(layout.mode)
      useCopilot.getState().claim('user-1')
      useCopilot.setState({ active: '17' })
      useUi.setState({ copilotOpen: true })
    }),
    render: () => (
      <Shell
        layout={layout}
        seed={(c) => seedCopilot(c, { messages: [fixtureMessage(), fixtureReply()] })}
      />
    ),
  }
}

export const Desktop = meta.story({
  tags: ['desktop-only'],
  render: () => <Shell layout={DESKTOP} />,
})

export const DesktopPanelsOpen = meta.story({
  tags: ['desktop-only'],
  beforeEach: seed(() => {
    const ui = useUi.getState()
    ui.select({ kind: 'scenario', id: 'scn-1' })
    ui.setDrawerTab('gaps')
  }),
  render: () => (
    <Shell
      layout={DESKTOP}
      instruments={withStale(['BTC@cme-continuous'])}
      seed={(c) => {
        seedGapQueries(c)
        withSelectedScenario()(c)
      }}
    />
  ),
})

export const Tablet = meta.story({
  tags: ['desktop-only'],
  beforeEach: seed(() => useUi.getState().setSidePanel('watchlist')),
  render: () => <Shell layout={TABLET} />,
})

export const Phone = meta.story({ render: () => <Shell layout={PHONE} /> })

export const PhoneDetailSheet = meta.story({
  beforeEach: seed(() => {
    useUi.getState().setLayoutMode('phone')
    useUi.getState().select({ kind: 'plan', id: '101' })
  }),
  render: () => <Shell layout={PHONE} seed={seedPlanQueries} />,
})

export const PhoneMarketSheet = meta.story({
  beforeEach: seed(() => useUi.getState().setMarketSheetOpen(true)),
  render: () => <Shell layout={PHONE} />,
})

export const PhoneLandscape = meta.story({ render: () => <Shell layout={LANDSCAPE} /> })

export const CopilotOpen = meta.story({ ...copilot(DESKTOP), tags: ['desktop-only'] })

export const CopilotOpenTablet = meta.story({ ...copilot(TABLET), tags: ['desktop-only'] })

export const CopilotOpenPhone = meta.story(copilot(PHONE))
