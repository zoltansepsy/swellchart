import { Outlet, useLocation } from 'react-router'

import type { Layout } from '@/app/layout'
import { BottomDrawer } from '@/app/shell/BottomDrawer'
import { Inspector } from '@/app/shell/Inspector'
import { LeftRail } from '@/app/shell/LeftRail'
import { DetailSheet, MarketSheet } from '@/app/shell/PhoneSheets'
import { NavRail, TabBar } from '@/app/shell/ScreenNav'
import { ShellHeader } from '@/app/shell/ShellHeader'
import { SidePanel } from '@/app/shell/SidePanel'
import { CommandPaletteHost } from '@/components/CommandPaletteHost'
import { HelpHost } from '@/components/HelpHost'
import { CopilotDrawer } from '@/features/copilot/CopilotDrawer'
import { ConnectedStaleBanner } from '@/features/live/StaleDataBanner'
import { MatchDialogHost } from '@/features/matches/MatchDialogHost'
import { PANEL } from '@/lib/panels'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

/**
 * The frame around every screen (spec: Layout). One fixed tree whose slots switch on and off, so
 * the screen's <Outlet /> never moves: a resize or a rotation must not remount the chart.
 *
 * Desktop: header, a narrow docked left rail, the chart, and an inspector and a drawer that slide
 * over the chart (closed by default). Tablet: an icon rail and one side panel over the chart.
 * Phone: a tab bar and bottom sheets; turned to landscape, the chart alone.
 */
export function ShellLayout({ layout }: { layout: Layout }) {
  const { mode, fullscreenChart: fullscreen } = layout
  const inspectorOpen = useUi((s) => s.inspectorOpen)
  const sidePanelOpen = useUi((s) => s.sidePanel !== 'closed')
  const copilotOpen = useUi((s) => s.copilotOpen) && mode !== 'phone'
  const onChart = useLocation().pathname === '/chart'
  // The banner stops at the panel's edge instead of running under it.
  const panelOpen = (mode === 'desktop' && inspectorOpen) || (mode === 'tablet' && sidePanelOpen)
  return (
    <div
      data-layout={mode}
      className={cn(
        'flex h-dvh flex-col bg-background text-foreground',
        // A phone's cutout is at a side in landscape; in portrait these insets are 0.
        mode === 'phone' && 'pr-[env(safe-area-inset-right)] pl-[env(safe-area-inset-left)]',
      )}
    >
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-lg focus:bg-popover focus:px-3 focus:py-2 focus:text-sm"
      >
        Skip to content
      </a>
      {!fullscreen && <ShellHeader mode={mode} />}
      <div className="flex min-h-0 flex-1">
        {mode === 'desktop' && !fullscreen && <LeftRail />}
        {mode === 'tablet' && !fullscreen && <NavRail />}
        <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden">
          <main
            id="main"
            tabIndex={-1}
            // Lists make room beside the copilot; padding would resize the chart, so it is overlaid.
            className={cn(
              'relative min-h-0 flex-1 overflow-auto outline-none',
              mode === 'desktop' && copilotOpen && !onChart && PANEL.copilotDesktop.room,
            )}
          >
            <Outlet />
          </main>
          <div
            id="stale-banner-slot"
            className={cn(
              'pointer-events-none absolute top-2 left-2 z-20',
              copilotOpen
                ? mode === 'desktop'
                  ? PANEL.copilotDesktop.banner
                  : PANEL.copilotTablet.banner
                : panelOpen
                  ? PANEL.side.banner
                  : 'right-2',
            )}
          >
            {/* A phone's chart says it in its own rows. */}
            {!(mode === 'phone' && onChart) && <ConnectedStaleBanner />}
          </div>
          {mode === 'tablet' && !fullscreen && <SidePanel />}
          {mode === 'desktop' && <Inspector />}
          {mode === 'desktop' && <BottomDrawer />}
          <CopilotDrawer mode={mode} />
        </div>
      </div>
      {mode === 'phone' && !fullscreen && <TabBar />}
      {mode === 'phone' && <DetailSheet />}
      {mode === 'phone' && <MarketSheet />}
      <CommandPaletteHost />
      <HelpHost />
      <MatchDialogHost />
    </div>
  )
}
