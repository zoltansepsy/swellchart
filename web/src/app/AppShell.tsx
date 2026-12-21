import { Bot, Command as CommandIcon } from 'lucide-react'
import { NavLink, Outlet } from 'react-router'

import { SCREENS } from '@/app/nav'
import { useShortcuts } from '@/app/useShortcuts'
import { CommandPalette } from '@/components/CommandPalette'
import { Button } from '@/components/ui/button'
import { CopilotDrawer } from '@/features/copilot/CopilotDrawer'
import { cn } from '@/lib/utils'
import { TIMEFRAMES, useUi } from '@/stores/ui'

/**
 * Responsive frame (spec: Layout). Phone under 768 px: full-width content and a bottom tab bar.
 * Tablet: a compact icon rail. Desktop from 1280 px: a labelled left rail for the watchlist and
 * timeframes. The inspector and bottom drawer join with the screens that fill them.
 */
export function AppShell() {
  useShortcuts()
  const timeframe = useUi((s) => s.timeframe)
  const setTimeframe = useUi((s) => s.setTimeframe)
  const setCopilotOpen = useUi((s) => s.setCopilotOpen)

  return (
    <div className="flex h-dvh flex-col bg-background text-foreground">
      <header className="flex h-12 shrink-0 items-center gap-3 border-b px-3">
        <span className="font-semibold">Swellchart</span>
        <span className="price text-sm text-muted-foreground">BTC</span>
        <div role="radiogroup" aria-label="Timeframe" className="ml-2 hidden gap-1 sm:flex">
          {TIMEFRAMES.map((tf) => (
            <Button
              key={tf}
              role="radio"
              aria-checked={tf === timeframe}
              size="xs"
              variant={tf === timeframe ? 'secondary' : 'ghost'}
              onClick={() => setTimeframe(tf)}
            >
              {tf}
            </Button>
          ))}
        </div>
        <div className="ml-auto flex items-center gap-1">
          <kbd className="hidden items-center gap-1 rounded-sm border px-1.5 text-xs text-muted-foreground md:flex">
            <CommandIcon className="size-3" aria-hidden />K
          </kbd>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Open copilot"
            className="hidden md:inline-flex"
            onClick={() => setCopilotOpen(true)}
          >
            <Bot />
          </Button>
        </div>
      </header>

      <div className="flex min-h-0 flex-1">
        <nav
          aria-label="Screens"
          className="hidden shrink-0 flex-col gap-1 border-r p-2 md:flex xl:w-56"
        >
          {SCREENS.map(({ path, label, icon: Icon }) => (
            <NavLink
              key={path}
              to={path}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-3 rounded-md px-2.5 py-2 text-sm text-muted-foreground hover:bg-accent hover:text-foreground',
                  isActive && 'bg-accent text-foreground',
                )
              }
            >
              <Icon className="size-4" aria-hidden />
              <span className="sr-only xl:not-sr-only">{label}</span>
            </NavLink>
          ))}
        </nav>
        <main className="min-w-0 flex-1 overflow-auto">
          <Outlet />
        </main>
      </div>

      <nav aria-label="Tabs" className="grid shrink-0 grid-cols-5 border-t md:hidden">
        {SCREENS.filter((s) => s.inTabBar).map(({ path, label, icon: Icon }) => (
          <NavLink
            key={path}
            to={path}
            className={({ isActive }) =>
              cn(
                'flex flex-col items-center gap-0.5 py-2 text-xs text-muted-foreground',
                isActive && 'text-primary',
              )
            }
          >
            <Icon className="size-5" aria-hidden />
            {label}
          </NavLink>
        ))}
        <button
          type="button"
          className="flex flex-col items-center gap-0.5 py-2 text-xs text-muted-foreground"
          onClick={() => setCopilotOpen(true)}
        >
          <Bot className="size-5" aria-hidden />
          Copilot
        </button>
      </nav>

      <CommandPalette />
      <CopilotDrawer />
    </div>
  )
}
