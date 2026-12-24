import { useId, useRef, useState, type ReactNode } from 'react'
import { flushSync } from 'react-dom'

import { Button } from '@/components/ui/button'
import { usePlan } from '@/features/plans/api'
import { sideWord } from '@/features/plans/format'
import { PlanStatusBadge } from '@/features/plans/parts'
import { formatPrice } from '@/lib/format'
import { SETUP_NAMES } from '@/lib/plans'
import type { Choice } from './draft'

const FIRST = 3
const MORE = 10

function Radio({
  checked,
  busy,
  name,
  onSelect,
  children,
}: {
  checked: boolean
  busy: boolean
  name: string
  onSelect: () => void
  children: ReactNode
}) {
  return (
    <label className="flex min-h-11 cursor-pointer items-center gap-2 px-2 py-1 md:min-h-8">
      <input
        type="radio"
        name={name}
        className="size-4 shrink-0 accent-primary"
        checked={checked}
        aria-disabled={busy || undefined}
        onChange={() => !busy && onSelect()}
      />
      <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">{children}</span>
    </label>
  )
}

function PlanOption({
  id,
  suggested,
  decimals,
}: {
  id: number
  suggested: boolean
  decimals: number
}) {
  const { plan } = usePlan(String(id))
  if (!plan) return <span>Plan #{id}</span>
  return (
    <>
      <span>
        #{id} {sideWord(plan.side)} · {SETUP_NAMES[plan.setup_type]} · {plan.timeframe}
      </span>
      <span className="price text-xs text-muted-foreground">
        entry {formatPrice(plan.entry.price.perp, decimals)}
      </span>
      <PlanStatusBadge status={plan.status} />
      {suggested && <span className="text-xs font-medium">Suggested</span>}
    </>
  )
}

interface Props {
  /** The match's own plan; null when it has none. */
  own: number | null
  others: readonly number[]
  suggested: boolean
  decimals: number
  /** undefined: nothing chosen yet. */
  choice: Choice | undefined
  busy: boolean
  onChoose: (choice: Choice) => void
}

export function PlanChoice({ own, others, suggested, decimals, choice, busy, onChoose }: Props) {
  const name = useId()
  const [shown, setShown] = useState(FIRST)
  const rest = others.length - shown
  const options = useRef<HTMLDivElement>(null)
  const listed = [...(own === null ? [] : [own]), ...others.slice(0, shown)]
  // A newer copy of the match may no longer offer the chosen plan: what is sent is always shown.
  const plans =
    typeof choice === 'number' && !listed.includes(choice) ? [...listed, choice] : listed
  return (
    <fieldset className="flex min-w-0 flex-col gap-1">
      <legend className="text-sm font-medium">Which plan?</legend>
      <div ref={options} className="mt-1 flex flex-col divide-y rounded-lg border">
        {plans.map((id) => (
          <Radio
            key={id}
            name={name}
            busy={busy}
            checked={choice === id}
            onSelect={() => onChoose(id)}
          >
            <PlanOption id={id} suggested={suggested && id === own} decimals={decimals} />
          </Radio>
        ))}
        {rest > 0 && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-11 justify-start md:h-8"
            aria-disabled={busy || undefined}
            onClick={() => {
              if (busy) return
              // The button may go away: the focus moves to the first plan it brought.
              flushSync(() => setShown((n) => n + MORE))
              options.current
                ?.querySelectorAll<HTMLInputElement>('input[type=radio]')
                [listed.length]?.focus()
            }}
          >
            Show {Math.min(rest, MORE)} more {Math.min(rest, MORE) === 1 ? 'plan' : 'plans'}
          </Button>
        )}
        <Radio name={name} busy={busy} checked={choice === null} onSelect={() => onChoose(null)}>
          None of my plans
        </Radio>
      </div>
    </fieldset>
  )
}
