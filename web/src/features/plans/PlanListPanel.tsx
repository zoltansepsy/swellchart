import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { QueryStates } from '@/components/QueryStates'
import { TableSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { useInstruments } from '@/features/instruments/instruments'
import { selectPlan, usePlanList } from '@/features/plans/api'
import { PLAN_FILTERS, planListQuery, type PlanFilter } from '@/features/plans/filters'
import { PlansEmpty } from '@/features/plans/PlansEmpty'
import { PlanTable } from '@/features/plans/PlanTable'
import { PortfolioBanner } from '@/features/plans/PortfolioBanner'
import { useUi } from '@/stores/ui'

/** The bottom drawer's Plans tab: a compact table, the guard and the way to the full screen. */
export function PlanListPanel() {
  const [filter, setFilter] = useState<PlanFilter>('open')
  const query = usePlanList(planListQuery(filter), { refetchInterval: 60_000 })
  const instruments = useInstruments().data
  const client = useQueryClient()
  const selection = useUi((s) => s.selection)
  const page = query.data
  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-2 pt-2">
        <Select value={filter} onValueChange={(v) => setFilter(v as PlanFilter)}>
          <SelectTrigger size="sm" aria-label="Status">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {PLAN_FILTERS.map((f) => (
              <SelectItem key={f.value} value={f.value}>
                {f.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {page && (
          <PortfolioBanner compact portfolio={page.portfolio} hasPlans={page.plans.length > 0} />
        )}
        <Button asChild variant="ghost" size="sm" className="ml-auto">
          <Link to="/plans">Open the Plans screen</Link>
        </Button>
      </div>
      <QueryStates
        query={query}
        label="trade plans"
        compact
        skeleton={<TableSkeleton label="trade plans" />}
        isEmpty={(data) => data.plans.length === 0}
        empty={
          page && (
            <PlansEmpty
              compact
              filter={filter}
              portfolio={page.portfolio}
              onShowOpen={() => setFilter('open')}
            />
          )
        }
      >
        {(data) => (
          <PlanTable
            plans={data.plans}
            instruments={instruments}
            selectedId={selection?.kind === 'plan' ? selection.id : null}
            onSelect={(plan) => selectPlan(client, plan)}
          />
        )}
      </QueryStates>
    </div>
  )
}
