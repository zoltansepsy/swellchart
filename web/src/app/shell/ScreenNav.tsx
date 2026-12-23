import { Bot } from 'lucide-react'
import { NavLink } from 'react-router'

import { SCREENS } from '@/app/nav'
import { useScreens } from '@/app/useScreens'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import { useCopilot } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

/** Desktop: the screens as header tabs. Settings is the gear on the right. */
export function HeaderNav() {
  const screens = useScreens().filter((s) => s.inTabBar || s.inHeader)
  return (
    <nav aria-label="Screens" className="flex items-center gap-1">
      {screens.map(({ path, label, icon: Icon }) => (
        <NavLink
          key={path}
          to={path}
          className={({ isActive }) =>
            cn(
              'flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-sm text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50',
              isActive && 'bg-accent text-foreground',
            )
          }
        >
          <Icon className="size-4" aria-hidden />
          {label}
        </NavLink>
      ))}
    </nav>
  )
}

/** Tablet: an icon rail with every screen, including Settings. */
export function NavRail() {
  const screens = useScreens()
  return (
    <nav
      aria-label="Screens"
      className="flex w-14 shrink-0 flex-col items-center gap-1 border-r bg-card py-2"
    >
      {screens.map(({ path, label, icon: Icon }) => (
        <Tooltip key={path}>
          <TooltipTrigger asChild>
            <NavLink
              to={path}
              aria-label={label}
              className={({ isActive }) =>
                cn(
                  'flex size-9 items-center justify-center rounded-lg text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50',
                  isActive && 'bg-accent text-foreground',
                )
              }
            >
              <Icon className="size-5" aria-hidden />
            </NavLink>
          </TooltipTrigger>
          <TooltipContent side="right">{label}</TooltipContent>
        </Tooltip>
      ))}
    </nav>
  )
}

/** Phone: the bottom tab bar. The copilot is a drawer, so its tab is a button. */
export function TabBar() {
  const setCopilotOpen = useUi((s) => s.setCopilotOpen)
  const unread = useCopilot((s) => s.unread.length > 0)
  const item =
    'flex h-14 flex-col items-center justify-center gap-0.5 text-xs text-muted-foreground outline-none focus-visible:bg-accent'
  return (
    <nav
      aria-label="Tabs"
      className="grid shrink-0 grid-cols-5 border-t bg-card pb-[env(safe-area-inset-bottom)]"
    >
      {SCREENS.filter((s) => s.inTabBar).map(({ path, label, icon: Icon }) => (
        <NavLink
          key={path}
          to={path}
          className={({ isActive }) =>
            cn(item, isActive && 'border-t-2 border-primary bg-accent text-primary')
          }
        >
          <Icon className="size-5" aria-hidden />
          {label}
        </NavLink>
      ))}
      <button type="button" className={item} onClick={() => setCopilotOpen(true)}>
        <span className="relative">
          <Bot className="size-5" aria-hidden />
          {unread && <span className="absolute -top-0.5 -right-1 size-2 rounded-full bg-primary" />}
        </span>
        Copilot
        {unread && <span className="sr-only">, new answer</span>}
      </button>
    </nav>
  )
}
