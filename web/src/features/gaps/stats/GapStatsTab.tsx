import { Layers } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useLocation, useNavigationType, useSearchParams } from 'react-router'

import { useLayout } from '@/app/layout'
import { EmptyState } from '@/components/EmptyState'
import { QueryStates } from '@/components/QueryStates'
import { CardSkeleton, ListSkeleton } from '@/components/Skeletons'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { useGapStats, useReconciliation } from '@/features/gaps/api'
import { marketLabel } from '@/features/gaps/format'
import { useGapMarkets } from '@/features/gaps/settings'
import { FillRateTable } from '@/features/gaps/stats/FillRateTable'
import {
  buildSeries,
  populationsFor,
  statsQuery,
  type PopulationId,
  type Split,
} from '@/features/gaps/stats/model'
import { Reconciliation } from '@/features/gaps/stats/Reconciliation'
import { SurvivalChart } from '@/features/gaps/stats/SurvivalChart'
import { plainName, useInstruments } from '@/features/instruments/instruments'
import type { GapStats, Reconciliation as Report } from '@/lib/gaps'

function untrackedNote(stats: GapStats | undefined): string | undefined {
  const n = stats?.untracked ?? 0
  return n > 0 ? `${n} gaps are not tracked yet and are left out.` : undefined
}

const DEFAULT_MARKET = 'BTC@cme-continuous'

/** Fill statistics for one market and gap type, then the seed reconciliation. */
export function GapStatsTab() {
  const [params] = useSearchParams()
  const markets = useGapMarkets()
  const instruments = useInstruments().data ?? []
  const { mode } = useLayout()
  const all = useMemo(() => [...markets.cme, ...markets.fvg], [markets])
  const [market, setMarket] = useState(() => {
    const fromUrl = params.get('market')
    return (
      fromUrl ??
      (markets.cme.includes(DEFAULT_MARKET) ? DEFAULT_MARKET : (all[0] ?? DEFAULT_MARKET))
    )
  })
  const populations = populationsFor(market, markets)
  const [typeId, setType] = useState<string | null>(() => params.get('type'))
  const population = populations.find((p) => p.id === typeId) ?? populations[0]
  const [split, setSplit] = useState<Split>(() => {
    const fromUrl = params.get('split')
    return fromUrl === 'direction' || fromUrl === 'size' ? fromUrl : 'none'
  })

  // A link that arrives while the tab is open (the inspector's "Fill statistics") applies too:
  // state is adjusted during render when the navigation changes, as React recommends.
  // Back, forward and the help panel's own history entry are no new link: the choices stay.
  const { key: navigation, search, state } = useLocation()
  const back = useNavigationType() === 'POP'
  const [seen, setSeen] = useState(navigation)
  if (seen !== navigation) setSeen(navigation)
  if (seen !== navigation && !back && !(state as { help?: boolean } | null)?.help) {
    const p = new URLSearchParams(search)
    const m = p.get('market')
    if (m) {
      setMarket(m)
      setType(p.get('type'))
    } else if (p.get('type')) {
      setType(p.get('type'))
    }
    const sp = p.get('split')
    if (sp === 'direction' || sp === 'size' || sp === 'none') setSplit(sp)
  }

  const query = population ? statsQuery(market, population, split) : {}
  const stats = useGapStats(query, { enabled: population !== undefined })
  const report = useReconciliation()

  const options = all.includes(market) ? all : [market, ...all]
  return (
    <div className="flex flex-col gap-8 p-4">
      <section aria-label="Fill statistics" className="flex flex-col gap-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex flex-col gap-1">
            <Label className="text-xs text-muted-foreground">Market</Label>
            <Select
              value={market}
              onValueChange={(next) => {
                setMarket(next)
                setType(null)
              }}
            >
              <SelectTrigger size="sm" aria-label="Market" className="min-w-36">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {options.map((key) => {
                  const { symbol, venue } = marketLabel(key, instruments)
                  return (
                    <SelectItem key={key} value={key}>
                      {markets.cme.includes(key)
                        ? plainName(symbol)
                        : `${plainName(symbol)}, ${venue}`}
                    </SelectItem>
                  )
                })}
              </SelectContent>
            </Select>
          </div>
          <div className="flex flex-col gap-1">
            <Label className="text-xs text-muted-foreground">Gap type</Label>
            <Select value={population?.id ?? ''} onValueChange={(v) => setType(v as PopulationId)}>
              <SelectTrigger size="sm" aria-label="Gap type" className="min-w-48">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {populations.map((p) => (
                  <SelectItem key={p.id} value={p.id}>
                    {p.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="flex flex-col gap-1">
            <Label className="text-xs text-muted-foreground">Split</Label>
            <ToggleGroup
              type="single"
              variant="outline"
              size="sm"
              spacing={0}
              aria-label="Split"
              value={split}
              onValueChange={(v) => v && setSplit(v as Split)}
            >
              <ToggleGroupItem value="none">None</ToggleGroupItem>
              <ToggleGroupItem value="direction">Direction</ToggleGroupItem>
              <ToggleGroupItem value="size">Size</ToggleGroupItem>
            </ToggleGroup>
          </div>
        </div>
        <QueryStates<GapStats>
          query={stats}
          label="fill statistics"
          skeleton={<CardSkeleton label="fill statistics" />}
          // Groups with nothing tracked (n = 0, only untracked gaps) have no curve to draw.
          isEmpty={(s) => s.groups.every((g) => g.n === 0)}
          empty={
            <EmptyState compact icon={Layers} title="No tracked gaps of this kind yet">
              {untrackedNote(stats.data)}
            </EmptyState>
          }
        >
          {(data) => {
            const series = population ? buildSeries(data, population, split) : []
            return (
              <div className="flex flex-col gap-4">
                <SurvivalChart
                  series={series.filter((s) => s.group.n > 0)}
                  height={mode === 'phone' ? 200 : 240}
                />
                <FillRateTable
                  series={series}
                  untracked={data.untracked}
                  trackedUntil={data.tracked_until.filter(
                    (w) => !query.instrument || query.instrument.includes(w.instrument),
                  )}
                  marketName={(key) => plainName(marketLabel(key, instruments).symbol)}
                />
              </div>
            )
          }}
        </QueryStates>
      </section>
      {/* The seed list is of Bitcoin CME gap levels. */}
      {market === DEFAULT_MARKET && (
        <QueryStates<Report>
          query={report}
          label="seed reconciliation"
          compact
          skeleton={<ListSkeleton label="seed reconciliation" />}
          isEmpty={() => false}
        >
          {(data) => <Reconciliation report={data} />}
        </QueryStates>
      )}
    </div>
  )
}
