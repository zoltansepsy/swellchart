import { useQueryClient } from '@tanstack/react-query'
import { Check } from 'lucide-react'
import { useEffect } from 'react'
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
import { useReturnFocus } from '@/hooks/useReturnFocus'
import { selectGap, useGapList } from '@/features/gaps/api'
import { formatGapDate, marketLabel, decimalsFor } from '@/features/gaps/format'
import { instrumentLabel, useInstruments } from '@/features/instruments/instruments'
import { formatPct, formatPrice } from '@/lib/format'
import type { PivotChoice } from '@/stores/ui'
import { TIMEFRAMES, useUi } from '@/stores/ui'

/**
 * Ctrl or ⌘ + K (spec: Interaction). Jumps to instruments, timeframes, overlays and screens;
 * scenarios, gaps and copilot questions join as their modules land.
 */
export function CommandPalette() {
  const open = useUi((s) => s.paletteOpen)
  const setOpen = useUi((s) => s.setPaletteOpen)
  const navigate = useNavigate()
  const returnFocus = useReturnFocus(open)
  const instrument = useUi((s) => s.instrument)
  const showGaps = useUi((s) => s.showGaps)
  const showFvgs = useUi((s) => s.showFvgs)
  const setInstrument = useUi((s) => s.setInstrument)
  const setTimeframe = useUi((s) => s.setTimeframe)
  const toggleGaps = useUi((s) => s.toggleGaps)
  const toggleFvgs = useUi((s) => s.toggleFvgs)
  const setCopilotOpen = useUi((s) => s.setCopilotOpen)
  const { data: instruments, isPending } = useInstruments()
  const client = useQueryClient()
  const pivots = useUi((s) => s.pivotSensitivity)
  const setPivots = useUi((s) => s.setPivotSensitivity)
  const openGaps = useGapList(
    {
      kind: ['cme_session', 'maintenance'],
      tier: ['primary'],
      status: ['open', 'partial'],
      limit: 200,
    },
    { enabled: open },
  )
  // The eight open gaps nearest to the price.
  const nearest = (openGaps.data?.gaps ?? [])
    .filter((g) => g.distance_pct !== null)
    .sort((a, b) => Math.abs(a.distance_pct!) - Math.abs(b.distance_pct!))
    .slice(0, 8)

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() === 'k' && (event.metaKey || event.ctrlKey)) {
        event.preventDefault()
        useUi.getState().setPaletteOpen(!useUi.getState().paletteOpen)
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
    <CommandDialog open={open} onOpenChange={setOpen} onCloseAutoFocus={returnFocus}>
      <Command>
        <CommandInput placeholder="Jump to an instrument, timeframe or screen…" />
        <CommandList>
          <CommandEmpty>Nothing found.</CommandEmpty>
          <CommandGroup heading="Instruments">
            {isPending && <CommandItem disabled>Loading instruments…</CommandItem>}
            {instruments?.map((i) => (
              <CommandItem
                key={i.key}
                value={`${i.symbol} ${i.venue} ${i.kind} ${i.key}`}
                onSelect={() => run(() => setInstrument(i.key))}
              >
                <span className="price">{i.symbol}</span>
                <span className="text-muted-foreground">{instrumentLabel(i)}</span>
                {i.key === instrument && <Check className="ml-auto" aria-label="Selected" />}
              </CommandItem>
            ))}
          </CommandGroup>
          <CommandGroup heading="Timeframe">
            {TIMEFRAMES.map((tf, i) => (
              <CommandItem key={tf} onSelect={() => run(() => setTimeframe(tf))}>
                {tf}
                <CommandShortcut>{i + 1}</CommandShortcut>
              </CommandItem>
            ))}
          </CommandGroup>
          <CommandGroup heading="Overlays">
            <CommandItem onSelect={() => run(toggleGaps)}>
              Gaps {showGaps ? 'off' : 'on'}
              <CommandShortcut>G</CommandShortcut>
            </CommandItem>
            <CommandItem onSelect={() => run(toggleFvgs)}>
              FVGs {showFvgs ? 'off' : 'on'}
              <CommandShortcut>F</CommandShortcut>
            </CommandItem>
          </CommandGroup>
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
          <CommandGroup heading="Pivots">
            {(['off', 'coarse', 'medium', 'fine'] as PivotChoice[]).map((choice) => (
              <CommandItem key={choice} onSelect={() => run(() => setPivots(choice))}>
                Pivots {choice}
                {pivots === choice && <Check className="ml-auto" aria-label="Selected" />}
              </CommandItem>
            ))}
          </CommandGroup>
          {openGaps.isPending && open && (
            <CommandGroup heading="Open gaps">
              <CommandItem disabled>Loading gaps…</CommandItem>
            </CommandGroup>
          )}
          {nearest.length > 0 && (
            <CommandGroup heading="Open gaps">
              {nearest.map((g) => {
                const { symbol } = marketLabel(g.instrument, instruments ?? [])
                const date = formatGapDate(g.formed_at)
                const level = formatPrice(
                  g.fill_target,
                  decimalsFor(g.instrument, instruments ?? []),
                )
                return (
                  <CommandItem
                    key={g.id}
                    value={`gap ${symbol} ${date} ${level}`}
                    onSelect={() => run(() => selectGap(client, g))}
                  >
                    <span className="price">
                      {symbol} · {date} · {level} · {formatPct(g.distance_pct! * 100, 1)}
                    </span>
                  </CommandItem>
                )
              })}
            </CommandGroup>
          )}
        </CommandList>
      </Command>
    </CommandDialog>
  )
}
