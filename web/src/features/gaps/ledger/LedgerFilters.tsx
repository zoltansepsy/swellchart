import { ArrowDown, ArrowUp } from 'lucide-react'
import { useId } from 'react'

import { IconButton } from '@/components/IconButton'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import type { GapMarkets } from '@/features/gaps/settings'
import {
  marketOptions,
  type LedgerColumn,
  type LedgerFilters as Filters,
  type LedgerSort,
} from '@/features/gaps/ledger/model'
import { useLedger } from '@/features/gaps/ledger/store'
import { label } from '@/features/help/terms'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'

function sortColumns(kind: Filters['kind'], status: Filters['status']) {
  const columns: { value: LedgerColumn; label: string }[] = [
    { value: 'date', label: 'Date' },
    { value: 'distance', label: label('away') },
    { value: 'fill', label: label('filled') },
    { value: 'age', label: status === 'open' ? label('gap-age') : 'Appeared' },
    { value: 'market', label: 'Market' },
    { value: 'level', label: kind === 'cme' ? `${label('fills-at')}, CME` : label('fills-at') },
  ]
  return columns
}

function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: { value: T; label: string }[]
  onChange: (value: T) => void
}) {
  return (
    <ToggleGroup
      type="single"
      variant="outline"
      size="sm"
      spacing={0}
      aria-label={label}
      value={value}
      // Clicking the chosen option again would deselect it: a filter always has a value.
      onValueChange={(next) => next && onChange(next as T)}
    >
      {options.map((o) => (
        <ToggleGroupItem key={o.value} value={o.value}>
          {o.label}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  )
}

function Pick({
  label,
  value,
  options,
  onChange,
  className,
}: {
  label: string
  value: string
  options: { value: string; label: string }[]
  onChange: (value: string) => void
  className?: string
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger size="sm" aria-label={label} className={className}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((o) => (
          <SelectItem key={o.value} value={o.value}>
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

const FVG_TFS: Timeframe[] = ['15m', '1h', '4h', '1d']

interface Props {
  variant: 'screen' | 'drawer'
  filters: Filters
  sort: LedgerSort
  /** Cards have no column heads to sort by: a picker does it. */
  cards: boolean
  markets: GapMarkets
  instruments: readonly Instrument[]
  showMinorSetting: boolean
  /** Where changes go: the shared store on the screen, the drawer's own state in the drawer. */
  onChange: (patch: Partial<Filters>) => void
}

export function LedgerFilters({
  variant,
  filters,
  sort,
  cards,
  markets,
  instruments,
  showMinorSetting,
  onChange: set,
}: Props) {
  const setColumn = useLedger((s) => s.setSort)
  const setDir = useLedger((s) => s.setSortDir)
  const minorId = useId()
  const minor = filters.minor ?? showMinorSetting
  const kind = variant === 'drawer' ? 'cme' : filters.kind

  return (
    <div className="flex flex-wrap items-center gap-2">
      {variant === 'screen' && (
        <Segmented
          label="Gap kind"
          value={filters.kind}
          options={[
            { value: 'cme', label: 'CME gaps' },
            { value: 'fvg', label: 'Fair value gaps' },
          ]}
          onChange={(value) => set({ kind: value })}
        />
      )}
      <Pick
        label="Market"
        value={filters.market}
        options={marketOptions(kind, markets, instruments)}
        onChange={(market) => set({ market })}
        className="min-w-32"
      />
      <Segmented
        label="Status"
        value={filters.status}
        options={[
          { value: 'open', label: 'Open' },
          { value: 'filled', label: 'Filled' },
          { value: 'all', label: 'All' },
        ]}
        onChange={(status) => set({ status })}
      />
      {kind === 'fvg' && (
        <Pick
          label="Candle length"
          value={filters.fvgTf}
          options={[
            { value: 'all', label: 'All candle lengths' },
            ...FVG_TFS.filter((tf) => markets.fvgTimeframes.includes(tf)).map((tf) => ({
              value: tf,
              label: tf,
            })),
          ]}
          onChange={(fvgTf) => set({ fvgTf: fvgTf as Timeframe | 'all' })}
        />
      )}
      {kind === 'cme' && (
        <div className="flex items-center gap-2">
          <Switch
            id={minorId}
            size="sm"
            checked={minor}
            onCheckedChange={(checked) => set({ minor: checked })}
          />
          <Label htmlFor={minorId} className="text-xs font-normal">
            Show minor gaps
            <span className="sr-only"> (default from Settings, Display)</span>
          </Label>
        </div>
      )}
      {cards && (
        <div className="flex items-center gap-1">
          <Pick
            label="Sort by"
            value={sort.column}
            options={sortColumns(kind, filters.status)}
            onChange={(column) => {
              // Picking a column sets its natural direction.
              if (column !== sort.column) setColumn(column as LedgerColumn)
            }}
          />
          <IconButton
            variant="outline"
            label={sort.dir === 'asc' ? 'Ascending' : 'Descending'}
            onClick={() => setDir(sort.dir === 'asc' ? 'desc' : 'asc')}
          >
            {sort.dir === 'asc' ? <ArrowUp aria-hidden /> : <ArrowDown aria-hidden />}
          </IconButton>
        </div>
      )}
    </div>
  )
}
