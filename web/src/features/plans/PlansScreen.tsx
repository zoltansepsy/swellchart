import { FlaskConical, Milestone } from 'lucide-react'
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentProps,
  type RefObject,
} from 'react'
import { Link, useSearchParams } from 'react-router'

import { useLayout } from '@/app/layout'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { pickInstrument, useInstruments } from '@/features/instruments/instruments'
import { usePlan, usePlanList } from '@/features/plans/api'
import {
  inFilter,
  parseFilter,
  PLAN_FILTERS,
  PLAN_LIST_LIMIT,
  planListQuery,
  type PlanFilter,
} from '@/features/plans/filters'
import { PlanCard } from '@/features/plans/PlanCard'
import { PlansEmpty } from '@/features/plans/PlansEmpty'
import { PortfolioBanner } from '@/features/plans/PortfolioBanner'
import { TradesToConfirm } from '@/features/plans/TradesToConfirm'
import { TrendBadge } from '@/features/trend/TrendBadge'
import { useStableCallback } from '@/hooks/useStableCallback'
import type { Plan } from '@/lib/plans'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

/**
 * `/plans?plan=<id>` (alert links) selects that plan once. It waits for the instrument to settle,
 * because picking one clears the selection, and tells the store the layout first: on a first load
 * this runs before the shell has.
 */
function usePlanLink(params: URLSearchParams, setParams: ReturnType<typeof useSearchParams>[1]) {
  const id = params.get('plan')
  const { mode } = useLayout()
  const instruments = useInstruments()
  const instrument = useUi((s) => s.instrument)
  const settled = instruments.data
    ? pickInstrument(instrument, instruments.data) === instrument
    : instruments.isError
  useEffect(() => {
    if (id === null || !settled) return
    const ui = useUi.getState()
    ui.setLayoutMode(mode)
    if (id !== '') ui.select({ kind: 'plan', id })
    setParams(
      (next) => {
        next.delete('plan')
        return next
      },
      { replace: true },
    )
  }, [id, settled, mode, setParams])
}

/**
 * One card of the list. `gone`: the list no longer holds the plan but its form is open, so it is
 * read by id instead.
 */
function ListedPlan({
  plan,
  gone,
  heading,
  ...card
}: { plan: Plan; gone: boolean; heading: RefObject<HTMLHeadingElement | null> } & Omit<
  ComponentProps<typeof PlanCard>,
  'plan' | 'variant'
>) {
  const lookup = usePlan(gone ? String(plan.id) : null, { fresh: true })
  const item = useRef<HTMLLIElement>(null)
  // A card that leaves with the focus in it hands it to the heading; a layout effect's cleanup
  // still finds the card in the page.
  useLayoutEffect(() => {
    const node = item.current
    const title = heading.current
    return () => {
      if (node?.contains(document.activeElement)) title?.focus()
    }
  }, [heading])
  return (
    <li ref={item} data-plan={plan.id}>
      <PlanCard variant="list" plan={(gone && lookup.plan) || plan} {...card} />
    </li>
  )
}

interface Pin {
  plan: Plan
  index: number
}

/** The list, with the plans whose form is open put back where they were. */
function withPinned(plans: readonly Plan[], pins: readonly Pin[]) {
  const entries = plans.map((plan) => ({ plan, gone: false }))
  for (const pin of [...pins].sort((a, b) => a.index - b.index)) {
    if (!entries.some((e) => e.plan.id === pin.plan.id)) {
      entries.splice(Math.min(pin.index, entries.length), 0, { plan: pin.plan, gone: true })
    }
  }
  return entries
}

/** The trade plans, filtered by status, with the portfolio guard. Analysis, not advice. */
export function PlansScreen() {
  const [params, setParams] = useSearchParams()
  const filter = parseFilter(params.get('status'))
  usePlanLink(params, setParams)
  const phone = useLayout().mode === 'phone'
  const query = usePlanList(planListQuery(filter), { refetchInterval: 60_000 })
  const selection = useUi((s) => s.selection)
  const inspectorOpen = useUi((s) => s.inspectorOpen)
  const heading = useRef<HTMLHeadingElement>(null)
  const [announcement, setAnnouncement] = useState('')

  const show = (next: PlanFilter) =>
    setParams(next === 'open' ? {} : { status: next }, { replace: true })
  // A card is leaving: keep the focus on the page, unless the user is busy elsewhere.
  const keepFocus = (id: number) => {
    const at = document.activeElement
    if (!at || at === document.body || at.closest(`[data-plan="${id}"]`)) heading.current?.focus()
  }
  const onStatusChange = useStableCallback((plan: Plan, message: string) => {
    setAnnouncement(message)
    if (!inFilter(filter, plan.status)) keepFocus(plan.id)
  })

  const page = query.data
  const [pinned, setPinned] = useState<{ filter: PlanFilter; pins: Pin[] }>({ filter, pins: [] })
  // On a new filter, once its list is here: keep the pins of the plans it still shows.
  if (pinned.filter !== filter && !query.isPlaceholderData) {
    const pins = pinned.pins.flatMap((pin) => {
      const index = page?.plans.findIndex((p) => p.id === pin.plan.id) ?? -1
      return index < 0 ? [] : [{ ...pin, index }]
    })
    setPinned({ filter, pins })
  }
  const entries = withPinned(page?.plans ?? [], pinned.pins)
  const onFormChange = useStableCallback((plan: Plan, open: boolean, endedHere: boolean) => {
    const index = entries.findIndex((e) => e.plan.id === plan.id)
    // A form ended elsewhere (the inspector, the phone's sheet) leaves the focus where the user is.
    // (A card that leaves while it holds the focus sees to it itself: `ListedPlan`.)
    if (!open && endedHere && !page?.plans.some((p) => p.id === plan.id)) keepFocus(plan.id)
    setPinned((prev) => {
      const others = prev.pins.filter((p) => p.plan.id !== plan.id)
      return { filter: prev.filter, pins: open ? [...others, { plan, index }] : others }
    })
  })
  return (
    <div className="h-full overflow-y-auto">
      <div className={cn('mx-auto flex max-w-3xl flex-col gap-4 p-4', inspectorOpen && 'xl:pr-84')}>
        <header className="flex flex-col gap-2">
          <h1 ref={heading} tabIndex={-1} className="text-xl font-semibold outline-none">
            Trade plans
          </h1>
          {/* The phone's tab bar is full. A row of their own: beside the title they would break it. */}
          {phone && (
            <div className="flex flex-wrap gap-2">
              <Button asChild variant="outline" size="sm">
                <Link to="/road-maps">
                  <Milestone aria-hidden />
                  Road maps
                </Link>
              </Button>
              <Button asChild variant="outline" size="sm">
                <Link to="/backtests">
                  <FlaskConical aria-hidden />
                  Backtests
                </Link>
              </Button>
            </div>
          )}
          <p className="text-sm text-muted-foreground">
            Plans for the perpetual, from the wave counts of its spot series. Analysis, not advice.
          </p>
          <TrendBadge />
          <ToggleGroup
            type="single"
            variant="outline"
            size="sm"
            spacing={1}
            className="flex-wrap justify-start"
            aria-label="Status"
            value={filter}
            // Radix sends an empty value when the pressed item is pressed again.
            onValueChange={(v) => v && show(v as PlanFilter)}
          >
            {PLAN_FILTERS.map((f) => (
              <ToggleGroupItem key={f.value} value={f.value}>
                {f.label}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </header>
        <p role="status" className="sr-only">
          {announcement}
        </p>

        {page && <PortfolioBanner portfolio={page.portfolio} hasPlans={page.plans.length > 0} />}
        <TradesToConfirm />

        <QueryStates
          query={query}
          label="trade plans"
          skeleton={<ListSkeleton rows={3} label="trade plans" />}
          isEmpty={() => entries.length === 0}
          empty={
            page && (
              <PlansEmpty
                filter={filter}
                portfolio={page.portfolio}
                onShowOpen={() => show('open')}
              />
            )
          }
        >
          {(data) => (
            <>
              <ul className="flex flex-col gap-3">
                {entries.map(({ plan, gone }) => (
                  <ListedPlan
                    key={plan.id}
                    plan={plan}
                    gone={gone}
                    heading={heading}
                    selected={selection?.kind === 'plan' && selection.id === String(plan.id)}
                    onStatusChange={onStatusChange}
                    onFormChange={onFormChange}
                  />
                ))}
              </ul>
              {data.plans.length === PLAN_LIST_LIMIT && (
                <p className="text-xs text-muted-foreground">
                  Showing the newest {PLAN_LIST_LIMIT}
                </p>
              )}
            </>
          )}
        </QueryStates>
      </div>
    </div>
  )
}
