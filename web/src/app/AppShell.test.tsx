import type { ComponentProps } from 'react'
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { AppShell } from '@/app/AppShell'
import { appScreens } from '@/app/router'
import { ShellLayout } from '@/app/shell/ShellLayout'
import { resetStores, withStale } from '@/test/fixtures'
import { setViewport } from '@/test/media'
import { seedGapQueries } from '@/test/gapFixtures'
import { seedNews, seedPanelNews } from '@/test/newsFixtures'
import { seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { withSelectedScenario } from '@/test/scenarioFixtures'
import { standInScreens } from '@/test/StandIns'
import { useCopilot } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

// Loaded here first: on a busy machine the first load takes more than a query's one second.
beforeAll(() => import('@/components/CommandPalette'))

// The Realtime channel is covered by features/live/realtime.test.ts.
vi.mock('@/features/live/useRealtimeEvents', () => ({ useRealtimeEvents: () => {} }))

function renderAt(path: string, seed?: ComponentProps<typeof Providers>['seed']) {
  return render(
    <Providers
      path={path}
      screens={appScreens}
      seed={(client) => {
        seedGapQueries(client, { gaps: [] })
        seedPlanQueries(client, { plans: [] })
        seedNews(client)
        seedPanelNews(client)
        seed?.(client)
      }}
    >
      <AppShell />
    </Providers>,
  )
}

// The screens load on demand. Loaded here first: otherwise a busy machine can spend more than a
// query's one second on the first transform of a screen's modules.
beforeAll(() =>
  Promise.all([
    import('@/features/chart/ChartScreen'),
    import('@/features/gaps/GapsScreen'),
    import('@/features/news/NewsPanel'),
    import('@/features/news/NewsScreen'),
    import('@/features/plans/PlansScreen'),
    import('@/features/scenarios/ScenariosScreen'),
    import('@/features/settings/SettingsScreen'),
  ]),
)
beforeEach(resetStores)

describe('AppShell on desktop', () => {
  it('shows the screen for the current route', async () => {
    renderAt('/gaps')
    expect(await screen.findByRole('heading', { name: 'No gaps yet' })).toBeInTheDocument()
  })

  it('navigates between screens', async () => {
    renderAt('/gaps')
    const nav = await screen.findByRole('navigation', { name: 'Screens' })
    await userEvent.click(nav.querySelector('a[href="/plans"]')!)
    // Screens load lazily, so the navigation completes once the heading appears.
    expect(await screen.findByRole('heading', { name: 'No trade plans yet' })).toBeInTheDocument()
  })

  it('switches timeframe with the number keys and toggles gaps with G', async () => {
    renderAt('/gaps')
    await screen.findByRole('heading', { name: 'No gaps yet' })
    await userEvent.keyboard('3')
    expect(useUi.getState().timeframe).toBe('4h')
    expect(screen.getByRole('radio', { name: '4h' })).toHaveAttribute('aria-checked', 'true')
    await userEvent.keyboard('g')
    expect(useUi.getState().showGaps).toBe(false)
    expect(screen.getByRole('button', { name: 'Gaps' })).toHaveAttribute('aria-pressed', 'false')
  })

  it('picks the default instrument and changes it from the watchlist', async () => {
    renderAt('/gaps')
    await screen.findByRole('heading', { name: 'No gaps yet' })
    expect(useUi.getState().instrument).toBe('BTCUSDT@binance-spot')
    const list = screen.getByRole('list', { name: 'Watchlist' })
    await userEvent.click(within(list).getByRole('button', { name: /^ESCME/ }))
    expect(useUi.getState().instrument).toBe('ES@cme-continuous')
  })

  it('opens the palette with Ctrl+K and picks an instrument', async () => {
    renderAt('/gaps')
    await screen.findByRole('heading', { name: 'No gaps yet' })
    await userEvent.keyboard('{Control>}k{/Control}')
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(await within(dialog).findByText('GC'))
    expect(useUi.getState().instrument).toBe('GC@cme-continuous')
    expect(useUi.getState().paletteOpen).toBe(false)
  })

  it('keeps the inspector and the drawer closed until asked', async () => {
    renderAt('/gaps')
    await screen.findByRole('heading', { name: 'No gaps yet' })
    expect(screen.queryByRole('complementary', { name: 'Inspector' })).toBeNull()
    expect(screen.queryByRole('region', { name: 'Gaps, plans and news' })).toBeNull()
  })

  it('shows the selection in the inspector', async () => {
    renderAt('/gaps', withSelectedScenario())
    await screen.findByRole('heading', { name: 'No gaps yet' })
    act(() => useUi.getState().select({ kind: 'scenario', id: 'scn-1' }))
    const inspector = await screen.findByRole('complementary', { name: 'Inspector' })
    expect(within(inspector).getByRole('heading', { name: 'Scenario' })).toBeInTheDocument()
    // The count's own title, not its id.
    expect(
      await within(inspector).findByRole('heading', { name: /^Impulse (up|down)$/ }),
    ).toBeInTheDocument()
    expect(within(inspector).queryByText('scn-1')).toBeNull()
  })

  it('opens the gap ledger drawer from the header', async () => {
    renderAt('/gaps')
    await screen.findByRole('heading', { name: 'No gaps yet' })
    await userEvent.click(screen.getByRole('button', { name: 'Gaps, plans and news' }))
    const drawer = await screen.findByRole('region', { name: 'Gaps, plans and news' })
    expect(
      await within(drawer).findByRole('link', { name: 'Open the Gaps screen' }),
    ).toBeInTheDocument()
    expect(within(drawer).getByRole('heading', { name: 'No gaps yet' })).toBeInTheDocument()
    await userEvent.click(within(drawer).getByRole('tab', { name: 'Plans' }))
    expect(
      await within(drawer).findByRole('heading', { name: 'No trade plans yet' }),
    ).toBeInTheDocument()
    await userEvent.click(within(drawer).getByRole('tab', { name: 'News' }))
    await userEvent.click(await within(drawer).findByRole('link', { name: 'Open the News screen' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'News' })).toBeInTheDocument()
  })
})

describe('AppShell with the copilot', () => {
  const main = () => document.getElementById('main')!
  const banner = () => document.getElementById('stale-banner-slot')!

  it('toggles from the header, which says when an answer is new', async () => {
    renderAt('/gaps')
    const toggle = await screen.findByRole('button', { name: 'Copilot' })
    await userEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-pressed', 'true')
    expect(await screen.findByRole('complementary', { name: 'Copilot' })).toBeInTheDocument()
    await userEvent.click(toggle)
    expect(useUi.getState().copilotOpen).toBe(false)
    act(() => useCopilot.setState({ unread: ['17'] }))
    expect(toggle).toHaveAccessibleName('Copilot, new answer')
  })

  it('makes room for the panel on lists, not under the chart', async () => {
    renderAt('/gaps')
    const heading = await screen.findByRole('heading', { name: 'No gaps yet' })
    act(() => useUi.getState().setDrawerOpen(true))
    act(() => useUi.getState().setCopilotOpen(true))
    expect(main()).toHaveClass('pr-112')
    expect(banner()).toHaveClass('right-[28.5rem]')
    expect(screen.getByRole('region', { name: 'Gaps, plans and news' })).toHaveClass('right-112')
    // The same node: the screen did not remount.
    expect(heading).toBeInTheDocument()
    act(() => useUi.getState().setCopilotOpen(false))
    expect(main()).not.toHaveClass('pr-112')
    expect(screen.getByRole('region', { name: 'Gaps, plans and news' })).toHaveClass('right-0')
  })

  it('overlays the chart', async () => {
    render(
      <Providers path="/chart" screens={standInScreens}>
        <ShellLayout layout={{ mode: 'desktop', fullscreenChart: false }} />
      </Providers>,
    )
    await screen.findByRole('navigation', { name: 'Screens' })
    act(() => useUi.getState().setCopilotOpen(true))
    expect(main()).not.toHaveClass('pr-112')
  })
})

describe('Backtests in the navigation', () => {
  it('is in the header on desktop', async () => {
    renderAt('/gaps')
    const nav = await screen.findByRole('navigation', { name: 'Screens' })
    expect(nav.querySelector('a[href="/backtests"]')).not.toBeNull()
  })

  it('is not in the phone tab bar', async () => {
    setViewport({ width: 390, height: 844, coarse: true })
    renderAt('/gaps')
    const tabs = await screen.findByRole('navigation', { name: 'Tabs' })
    expect(tabs.querySelector('a[href="/backtests"]')).toBeNull()
  })
})

describe('AppShell on a phone', () => {
  beforeEach(() => setViewport({ width: 390, height: 844, coarse: true }))

  it('has a tab bar with the copilot', async () => {
    renderAt('/gaps')
    const tabs = await screen.findByRole('navigation', { name: 'Tabs' })
    await userEvent.click(within(tabs).getByRole('button', { name: 'Copilot' }))
    expect(useUi.getState().copilotOpen).toBe(true)
  })

  it('opens the market sheet from the header', async () => {
    renderAt('/gaps')
    await screen.findByRole('heading', { name: 'No gaps yet' })
    await userEvent.click(screen.getByRole('button', { name: /BTCUSDT · Binance spot · 1d/ }))
    const dialog = await screen.findByRole('dialog', { name: 'Market' })
    await userEvent.click(within(dialog).getByRole('button', { name: /^ESCME/ }))
    expect(useUi.getState().instrument).toBe('ES@cme-continuous')
    expect(useUi.getState().marketSheetOpen).toBe(false)
  })

  it('leads from the market sheet to the news, closing the sheet', async () => {
    renderAt('/gaps')
    await screen.findByRole('heading', { name: 'No gaps yet' })
    await userEvent.click(screen.getByRole('button', { name: /BTCUSDT · Binance spot · 1d/ }))
    const dialog = await screen.findByRole('dialog', { name: 'Market' })
    await userEvent.click(within(dialog).getByRole('link', { name: 'News' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'News' })).toBeInTheDocument()
    expect(useUi.getState().marketSheetOpen).toBe(false)
  })

  it('shows a selection in a bottom sheet', async () => {
    renderAt('/gaps')
    await screen.findByRole('heading', { name: 'No gaps yet' })
    act(() => useUi.getState().select({ kind: 'plan', id: 'plan-1' }))
    expect(await screen.findByRole('dialog', { name: 'Trade plan' })).toBeInTheDocument()
    expect(screen.queryByRole('complementary', { name: 'Inspector' })).toBeNull()
  })
})

describe('AppShell on a tablet', () => {
  beforeEach(() => setViewport({ width: 1024, height: 768 }))

  it('slides a side panel over the chart', async () => {
    renderAt('/gaps')
    await screen.findByRole('heading', { name: 'No gaps yet' })
    expect(screen.queryByRole('complementary', { name: 'Side panel' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Side panel' }))
    const panel = await screen.findByRole('complementary', { name: 'Side panel' })
    expect(within(panel).getByRole('tab', { name: 'Watchlist' })).toBeInTheDocument()
    expect(within(panel).getByRole('list', { name: 'Watchlist' })).toBeInTheDocument()
  })
})

describe('ShellLayout', () => {
  it('shows only the screen on a landscape phone', async () => {
    render(
      <Providers screens={standInScreens}>
        <ShellLayout layout={{ mode: 'phone', fullscreenChart: true }} />
      </Providers>,
    )
    expect(screen.queryByRole('banner')).toBeNull()
    expect(screen.queryByRole('navigation')).toBeNull()
    expect(screen.getByRole('main')).toBeInTheDocument()
  })

  it('keeps the stale-data banner clear of an open inspector', async () => {
    render(
      <Providers screens={standInScreens} instruments={withStale(['BTC@cme-continuous'])}>
        <ShellLayout layout={{ mode: 'desktop', fullscreenChart: false }} />
      </Providers>,
    )
    const banner = (await screen.findByText(/no new bar since/)).closest('[role="status"]')!
    expect(banner.parentElement).toHaveClass('right-2')
    act(() => useUi.getState().select({ kind: 'scenario', id: 'scn-1' }))
    expect(banner.parentElement).toHaveClass('right-[20.5rem]')
    expect(banner.parentElement).not.toHaveClass('right-2')
  })

  it('keeps the same screen element across every layout change', async () => {
    render(
      <Providers screens={standInScreens}>
        <AppShell />
      </Providers>,
    )
    const chart = () => screen.getByRole('status', { name: 'Loading chart' })
    const first = await screen.findByRole('status', { name: 'Loading chart' })
    const modes: [Parameters<typeof setViewport>[0], string][] = [
      [{ width: 1024, height: 768, coarse: false }, 'tablet'],
      [{ width: 390, height: 844, coarse: true }, 'phone'],
      [{ width: 844, height: 390, coarse: true }, 'phone'],
      [{ width: 1440, height: 900, coarse: false }, 'desktop'],
    ]
    for (const [viewport, mode] of modes) {
      act(() => setViewport(viewport))
      expect(document.querySelector('[data-layout]')).toHaveAttribute('data-layout', mode)
      expect(chart()).toBe(first)
    }
  })
})
