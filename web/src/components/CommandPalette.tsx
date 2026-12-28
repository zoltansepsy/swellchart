import { useQueryClient } from '@tanstack/react-query'
import { useCommandState } from 'cmdk'
import { ChartLine, Check, CircleHelp } from 'lucide-react'
import { useNavigate } from 'react-router'

import { useScreens } from '@/app/useScreens'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandShortcut,
} from '@/components/ui/command'
import { PALETTE_PLACEHOLDER } from '@/components/palettePlaceholder'
import { paletteFilter } from '@/features/copilot/ask'
import { ALIASES, KEYS, termName } from '@/features/help/search'
import { label as termLabel, type TermKey } from '@/features/help/terms'
import { AskItem } from '@/features/copilot/AskItem'
import { selectGap, useGapList } from '@/features/gaps/api'
import { formatGapDate, marketLabel, decimalsFor } from '@/features/gaps/format'
import {
  instrumentDetail,
  instrumentTitle,
  isBitcoin,
  plainName,
  useListedInstruments,
} from '@/features/instruments/instruments'
import { formatPct, formatPrice } from '@/lib/format'
import { useCopilot } from '@/stores/copilot'
import type { PivotChoice } from '@/stores/ui'
import { useAccountConnected } from '@/features/account/queries'
import { SHOWN_COUNTS, useScenarios } from '@/features/scenarios/api'
import { likelihoodText, scenarioTitle } from '@/features/scenarios/format'
import { TIMEFRAMES, useUi } from '@/stores/ui'

interface Props {
  /** Held by the host, so that what is typed while this code loads is here when it arrives. */
  search: string
  onSearch: (search: string) => void
  /** The question went to the copilot, whose field takes the focus. */
  onAsk: () => void
  /** The help panel is wanted, at a word or at its start. */
  onHelp: (term: TermKey | null) => void
}

/** The list's old name, which still finds its switches. */
const LIST = 'overlays'

/** The words of the help panel, listed only once something is typed: there are many. */
function HelpItems({ onSelect }: { onSelect: (term: TermKey | null) => void }) {
  const searching = useCommandState((s) => s.search.trim() !== '')
  return (
    <CommandGroup heading="Help">
      <CommandItem onSelect={() => onSelect(null)}>
        <CircleHelp aria-hidden />
        Help
        <CommandShortcut>?</CommandShortcut>
      </CommandItem>
      {searching &&
        KEYS.map((key) => (
          <CommandItem
            key={key}
            value={`Help: ${termName(key)}`}
            keywords={[...(ALIASES[key] ?? [])]}
            onSelect={() => onSelect(key)}
          >
            Help: {termName(key)}
          </CommandItem>
        ))}
    </CommandGroup>
  )
}

/** The palette's contents, inside the host's dialog. Loaded on first use, with cmdk. */
export default function CommandPalette({ search, onSearch, onAsk, onHelp }: Props) {
  const open = useUi((s) => s.paletteOpen)
  const setOpen = useUi((s) => s.setPaletteOpen)
  const navigate = useNavigate()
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
  const { data: instruments, isPending } = useListedInstruments()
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
  // A market without wave counts and fair value gaps is not offered them.
  const analysis = instrument === null || isBitcoin(instrument)
  const counts = useScenarios(instrument, timeframe, { enabled: open && analysis })

  const run = (action: () => void) => {
    setOpen(false)
    action()
  }

  return (
    <Command filter={paletteFilter}>
      <CommandInput
        autoFocus
        value={search}
        onValueChange={onSearch}
        placeholder={PALETTE_PLACEHOLDER}
      />
      <CommandList>
        <CommandEmpty>Nothing found.</CommandEmpty>
        <CommandGroup heading="Instruments">
          {isPending && <CommandItem disabled>Loading instruments…</CommandItem>}
          {instruments?.map((i) => (
            <CommandItem
              key={i.key}
              // Another coin and the index are found by their plain names too.
              value={[
                i.symbol,
                i.venue,
                i.kind,
                i.key,
                ...(isBitcoin(i.symbol) ? [] : [instrumentTitle(i), plainName(i.symbol)]),
              ].join(' ')}
              onSelect={() => run(() => setInstrument(i.key))}
            >
              <span className={instrumentTitle(i) === i.symbol ? 'price' : undefined}>
                {instrumentTitle(i)}
              </span>
              <span className="text-muted-foreground">{instrumentDetail(i)}</span>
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
        {analysis && instrument !== null && (counts.isPending || counts.data?.length) ? (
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
                  {likelihoodText(s.relative_confidence)} of the ranking
                </span>
              </CommandItem>
            ))}
          </CommandGroup>
        ) : null}
        <CommandGroup heading="Layers">
          <CommandItem keywords={[LIST]} onSelect={() => run(toggleGaps)}>
            CME gaps {showGaps ? 'off' : 'on'}
            <CommandShortcut>G</CommandShortcut>
          </CommandItem>
          {analysis && (
            <>
              <CommandItem keywords={[LIST, 'FVG', 'FVGs']} onSelect={() => run(toggleFvgs)}>
                Fair value gaps {showFvgs ? 'off' : 'on'}
                <CommandShortcut>F</CommandShortcut>
              </CommandItem>
              <CommandItem keywords={[LIST]} onSelect={() => run(toggleScenarios)}>
                Wave counts {showScenarios ? 'off' : 'on'}
              </CommandItem>
            </>
          )}
          {connected && (
            <CommandItem keywords={[LIST, 'positions']} onSelect={() => run(togglePositions)}>
              Your position {showPositions ? 'off' : 'on'}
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
          <CommandItem onSelect={() => run(() => void navigate('/market-cap'))}>
            <ChartLine aria-hidden />
            {termLabel('market-cap')}
          </CommandItem>
        </CommandGroup>
        <HelpItems onSelect={(term) => run(() => onHelp(term))} />
        <CommandGroup heading="Copilot">
          <AskItem
            onAsk={(question) => {
              onAsk()
              run(() => {
                useCopilot.getState().ask(question ?? '')
                setCopilotOpen(true)
              })
            }}
          />
        </CommandGroup>
        <CommandGroup heading="Swing points">
          {(['off', 'coarse', 'medium', 'fine'] as PivotChoice[]).map((choice) => (
            <CommandItem
              key={choice}
              keywords={[LIST, 'pivots']}
              onSelect={() => run(() => setPivots(choice))}
            >
              Swing points {choice}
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
              const name = isBitcoin(symbol) ? symbol : plainName(symbol)
              const date = formatGapDate(g.formed_at)
              const level = formatPrice(g.fill_target, decimalsFor(g.instrument, instruments ?? []))
              return (
                <CommandItem
                  key={g.id}
                  value={`gap ${symbol} ${name} ${date} ${level}`}
                  onSelect={() => run(() => selectGap(client, g))}
                >
                  <span className="price">
                    {name} · {date} · {level} · {formatPct(g.distance_pct! * 100, 1)}
                  </span>
                </CommandItem>
              )
            })}
          </CommandGroup>
        )}
      </CommandList>
    </Command>
  )
}
