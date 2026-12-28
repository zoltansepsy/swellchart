import {
  Bot,
  ChevronDown,
  CircleHelp,
  PanelBottom,
  PanelRight,
  Search,
  Settings,
} from 'lucide-react'
import { NavLink, useLocation } from 'react-router'

import type { LayoutMode } from '@/app/layout'
import { HeaderNav } from '@/app/shell/ScreenNav'
import { TimeframePicker } from '@/app/shell/TimeframePicker'
import { IconButton } from '@/components/IconButton'
import { Button } from '@/components/ui/button'
import { showHelp } from '@/features/help/helpStore'
import { instrumentName, shortName, useInstruments } from '@/features/instruments/instruments'
import { ConnectionStatus } from '@/features/live/ConnectionStatus'
import { NotificationTray } from '@/features/live/NotificationTray'
import { modKeyLabel } from '@/lib/platform'
import { cn } from '@/lib/utils'
import { useCopilot } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

function Logo({ withName }: { withName: boolean }) {
  return (
    <span className="flex items-center gap-2 font-semibold">
      <img src="/favicon.svg" alt="" className="size-6 shrink-0" />
      {withName ? 'Swellchart' : <span className="sr-only">Swellchart</span>}
    </span>
  )
}

/** The market button of tablet and phone: the instrument and timeframe, opening the market panel. */
function MarketButton({
  onClick,
  pressed,
  short,
  className,
}: {
  onClick: () => void
  pressed?: boolean
  /** A phone: the short name only; the venue and the candle length stand by the chart. */
  short?: boolean
  className?: string
}) {
  const instrument = useUi((s) => s.instrument)
  const timeframe = useUi((s) => s.timeframe)
  const instruments = useInstruments()
  // The venue too: Binance spot and the Bybit perpetual are both BTCUSDT.
  const found = instruments.data?.find((i) => i.key === instrument)
  const name = found ? instrumentName(found) : (instrument?.split('@')[0] ?? 'Market')
  return (
    <Button
      variant="ghost"
      size="sm"
      data-market-button
      className={cn('min-w-0 shrink', className)}
      aria-pressed={pressed}
      // In two parts for the eye; read as one line.
      aria-label={short ? `${name}, ${timeframe}. Choose market` : `${name} · ${timeframe}`}
      onClick={onClick}
    >
      {/* Only the name is cut: the timeframe stays. */}
      <span className="price flex max-w-[16rem] min-w-0">
        <span className="truncate">{short && found ? shortName(found) : name}</span>
        {!short && <span className="shrink-0 whitespace-pre"> · {timeframe}</span>}
      </span>
      <ChevronDown aria-hidden />
    </Button>
  )
}

function SearchButton({ withLabel }: { withLabel: boolean }) {
  const setPaletteOpen = useUi((s) => s.setPaletteOpen)
  const shortcut = `${modKeyLabel()} K`
  if (!withLabel)
    return (
      <IconButton label="Search" shortcut={shortcut} onClick={() => setPaletteOpen(true)}>
        <Search />
      </IconButton>
    )
  return (
    <Button variant="outline" size="sm" onClick={() => setPaletteOpen(true)}>
      <Search aria-hidden />
      Search…
      <kbd aria-hidden className="price ml-2 text-xs text-muted-foreground">
        {modKeyLabel()} K
      </kbd>
    </Button>
  )
}

function SettingsLink() {
  return (
    <IconButton label="Settings" asChild>
      <NavLink to="/settings">
        <Settings />
      </NavLink>
    </IconButton>
  )
}

function HelpButton() {
  return (
    <IconButton label="Help" shortcut="?" aria-keyshortcuts="?" onClick={() => showHelp()}>
      <CircleHelp />
    </IconButton>
  )
}

/** The top bar. What it holds depends on the layout (spec: Layout). */
export function ShellHeader({ mode }: { mode: LayoutMode }) {
  // Elsewhere nothing else says the venue and the candle length.
  const onChart = useLocation().pathname === '/chart'
  const inspectorOpen = useUi((s) => s.inspectorOpen)
  const setInspectorOpen = useUi((s) => s.setInspectorOpen)
  const drawerOpen = useUi((s) => s.drawerOpen)
  const setDrawerOpen = useUi((s) => s.setDrawerOpen)
  const sidePanel = useUi((s) => s.sidePanel)
  const setSidePanel = useUi((s) => s.setSidePanel)
  const selection = useUi((s) => s.selection)
  const setMarketSheetOpen = useUi((s) => s.setMarketSheetOpen)
  const copilotOpen = useUi((s) => s.copilotOpen)
  const setCopilotOpen = useUi((s) => s.setCopilotOpen)
  const unread = useCopilot((s) => s.unread.length > 0)

  const copilot = (
    <IconButton
      label="Copilot"
      variant={copilotOpen ? 'secondary' : 'ghost'}
      className="relative"
      aria-label={unread ? 'Copilot, new answer' : 'Copilot'}
      data-panel-toggle="copilot"
      aria-pressed={copilotOpen}
      onClick={() => setCopilotOpen(!copilotOpen)}
    >
      <Bot />
      {unread && <span className="absolute top-1 right-1 size-2 rounded-full bg-primary" />}
    </IconButton>
  )

  return (
    <header
      className={cn(
        'flex h-[calc(3rem+env(safe-area-inset-top))] shrink-0 items-center gap-3 border-b bg-card px-3 pt-[env(safe-area-inset-top)]',
        // On 360 px a market's whole name needs the room between the parts.
        mode === 'phone' && 'gap-1.5 px-2',
      )}
    >
      {mode === 'desktop' && (
        <>
          <Logo withName />
          <HeaderNav />
          <div className="ml-auto flex items-center gap-2">
            <ConnectionStatus />
            <SearchButton withLabel />
            <NotificationTray />
            <IconButton
              label="Lists"
              variant={drawerOpen ? 'secondary' : 'ghost'}
              data-panel-toggle="drawer"
              aria-pressed={drawerOpen}
              onClick={() => setDrawerOpen(!drawerOpen)}
            >
              <PanelBottom />
            </IconButton>
            <IconButton
              label="Details"
              variant={inspectorOpen ? 'secondary' : 'ghost'}
              data-panel-toggle="inspector"
              aria-pressed={inspectorOpen}
              onClick={() => setInspectorOpen(!inspectorOpen)}
            >
              <PanelRight />
            </IconButton>
            {copilot}
            <SettingsLink />
            <HelpButton />
          </div>
        </>
      )}
      {mode === 'tablet' && (
        <>
          <Logo withName={false} />
          <MarketButton
            pressed={sidePanel === 'watchlist'}
            onClick={() => setSidePanel(sidePanel === 'watchlist' ? 'closed' : 'watchlist')}
          />
          {/* The chart has them in the row above it. */}
          {!onChart && <TimeframePicker />}
          <div className="ml-auto flex items-center gap-2">
            <ConnectionStatus compact />
            <SearchButton withLabel={false} />
            <NotificationTray />
            <IconButton
              label="Side panel"
              variant={sidePanel !== 'closed' ? 'secondary' : 'ghost'}
              data-panel-toggle="side"
              aria-pressed={sidePanel !== 'closed'}
              onClick={() =>
                setSidePanel(
                  sidePanel === 'closed' ? (selection ? 'details' : 'watchlist') : 'closed',
                )
              }
            >
              <PanelRight />
            </IconButton>
            {copilot}
            <HelpButton />
          </div>
        </>
      )}
      {mode === 'phone' && (
        <>
          <Logo withName={false} />
          <MarketButton short={onChart} className="px-1" onClick={() => setMarketSheetOpen(true)} />
          <div className="ml-auto flex items-center gap-0.5">
            <SearchButton withLabel={false} />
            <NotificationTray />
            <SettingsLink />
          </div>
        </>
      )}
    </header>
  )
}
