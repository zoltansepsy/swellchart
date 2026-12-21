import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'

import { SCREENS } from '@/app/nav'
import {
  Command,
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandShortcut,
} from '@/components/ui/command'
import { TIMEFRAMES, useUi } from '@/stores/ui'

/**
 * Ctrl or ⌘ + K (spec: Interaction). Jumps to screens and timeframes for now; instruments,
 * scenarios, gaps and copilot questions join as their modules land.
 */
export function CommandPalette() {
  const [open, setOpen] = useState(false)
  const navigate = useNavigate()
  const setTimeframe = useUi((s) => s.setTimeframe)
  const setCopilotOpen = useUi((s) => s.setCopilotOpen)

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() === 'k' && (event.metaKey || event.ctrlKey)) {
        event.preventDefault()
        setOpen((o) => !o)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const run = (action: () => void) => {
    setOpen(false)
    action()
  }

  return (
    <CommandDialog open={open} onOpenChange={setOpen}>
      <Command>
        <CommandInput placeholder="Jump to a screen or timeframe…" />
        <CommandList>
          <CommandEmpty>Nothing found.</CommandEmpty>
          <CommandGroup heading="Screens">
            {SCREENS.map(({ path, label, icon: Icon }) => (
              <CommandItem key={path} onSelect={() => run(() => void navigate(path))}>
                <Icon aria-hidden />
                {label}
              </CommandItem>
            ))}
            <CommandItem onSelect={() => run(() => setCopilotOpen(true))}>
              Ask the copilot
            </CommandItem>
          </CommandGroup>
          <CommandGroup heading="Timeframe">
            {TIMEFRAMES.map((tf, i) => (
              <CommandItem key={tf} onSelect={() => run(() => setTimeframe(tf))}>
                {tf}
                <CommandShortcut>{i + 1}</CommandShortcut>
              </CommandItem>
            ))}
          </CommandGroup>
        </CommandList>
      </Command>
    </CommandDialog>
  )
}
