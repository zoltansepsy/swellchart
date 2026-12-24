import { useQueryClient } from '@tanstack/react-query'
import { Check } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router'

import { useScreens } from '@/app/useScreens'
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
import { paletteFilter } from '@/features/copilot/ask'
import { AskItem } from '@/features/copilot/AskItem'
import { selectGap, useGapList } from '@/features/gaps/api'
import { formatGapDate, marketLabel, decimalsFor } from '@/features/gaps/format'
import { instrumentLabel, useInstruments } from '@/features/instruments/instruments'
import { formatPct, formatPrice } from '@/lib/format'
import { useCopilot } from '@/stores/copilot'
import type { PivotChoice } from '@/stores/ui'
import { useAccountConnected } from '@/features/account/queries'
import { SHOWN_COUNTS, useScenarios } from '@/features/scenarios/api'
import { likelihoodText, scenarioTitle } from '@/features/scenarios/format'
import { TIMEFRAMES, useUi } from '@/stores/ui'

/**
 * Ctrl or ⌘ + K (spec: Interaction). Jumps to instruments, timeframes, counts, gaps, overlays and
 * screens, and hands a typed question to the copilot.
 */
export function CommandPalette() {
  const open = useUi((s) => s.paletteOpen)
  const setOpen = useUi((s) => s.setPaletteOpen)
  const navigate = useNavigate()
  const returnFocus = useReturnFocus(open)
  const screens = useScreens()
  const instrument = useUi((s) => s.instrument)
  const showGaps = useUi((s) => s.showGaps)
  const showFvgs = useUi((s) => s.showFvgs)
  const showScenarios = useUi((s) => s.showScenarios)
  const timeframe = useUi((s) => s.timeframe)
  const select = useUi((s) => s.select)
  const setInstrument = useUi((s) => s.setInstrument)
  const setTimeframe = useUi((s) => s.setTimeframe)
  const toggleGaps = useUi((s) => s.toggleGaps)
  const toggleFvgs = useUi((s) => s.toggleFvgs)
  const toggleScenarios = useUi((s) => s.toggleScenarios)
  const showPositions = useUi((s) => s.showPositions)
  const togglePositions = useUi((s) => s.togglePositions)
  const connected = useAccountConnected()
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
  const counts = useScenarios(instrument, timeframe, { enabled: open })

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

  /** The copilot's field takes focus then: the palette must not pull it back. */
  const asked = useRef(false)
  const onCloseAutoFocus = (event: Event) => {
    if (!asked.current) return returnFocus(event)
    asked.current = false
    event.preventDefault()
  }

  const run = (action: () => void) => {
    setOpen(false)
    action()
  }

  return (
    <CommandDialog open={open} onOpenChange={setOpen} onCloseAutoFocus={onCloseAutoFocus}>
      <Command filter={paletteFilter}>
        <CommandInput placeholder="Jump to a screen, or ask the copilot…" />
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
          {instrument !== null && (counts.isPending || counts.data?.length) ? (
            <CommandGroup heading="Wave counts">
              {counts.isPending && counts.fetchStatus !== 'idle' && (
                <CommandItem disabled>Loading wave counts…</CommandItem>
              )}
              {counts.data?.slice(0, SHOWN_COUNTS).map((s) => (
                <CommandItem
                  key={s.scenario_id}
                  value={`count ${s.rank} ${scenarioTitle(s)} ${s.scenario_id}`}
                  onSelect={() => run(() => select({ kind: 'scenario', id: s.scenario_id }))}
                >
                  <span className="price">{s.rank}</span>
                  {scenarioTitle(s)}
                  <span className="price ml-auto text-muted-foreground">
                    {likelihoodText(s.relative_confidence)}
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
          ) : null}
          <CommandGroup heading="Overlays">
            <CommandItem onSelect={() => run(toggleGaps)}>
              Gaps {showGaps ? 'off' : 'on'}
              <CommandShortcut>G</CommandShortcut>
            </CommandItem>
            <CommandItem onSelect={() => run(toggleFvgs)}>
              FVGs {showFvgs ? 'off' : 'on'}
              <CommandShortcut>F</CommandShortcut>
            </CommandItem>
            <CommandItem onSelect={() => run(toggleScenarios)}>
              Scenarios {showScenarios ? 'off' : 'on'}
            </CommandItem>
            {connected && (
              <CommandItem onSelect={() => run(togglePositions)}>
                Positions {showPositions ? 'off' : 'on'}
              </CommandItem>
            )}
          </CommandGroup>
          <CommandGroup heading="Screens">
            {screens.map(({ path, label, icon: Icon }) => (
              <CommandItem key={path} onSelect={() => run(() => void navigate(path))}>
                <Icon aria-hidden />
                {label}
              </CommandItem>
            ))}
          </CommandGroup>
          <CommandGroup heading="Copilot">
            <AskItem
              onAsk={(question) => {
                asked.current = true
                run(() => {
                  useCopilot.getState().ask(question ?? '')
                  setCopilotOpen(true)
                })
              }}
            />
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
