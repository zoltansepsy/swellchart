import type { ReactNode } from 'react'

import { Hint } from '@/components/Hint'
import { Said } from '@/components/Said'
import { label as termLabel, type TermKey } from '@/features/help/terms'
import { cn } from '@/lib/utils'

export type FactTone = 'invalidation' | 'target' | 'bull' | 'bear' | 'warning' | 'gap-cme'

const TONE: Record<FactTone, string> = {
  invalidation: 'text-invalidation',
  target: 'text-target',
  bull: 'text-bull',
  bear: 'text-bear',
  warning: 'text-warning',
  'gap-cme': 'text-gap-cme',
}

/** The list that holds `Fact`s: two columns, four where there is room. */
export function FactGrid({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <dl className={cn('grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4', className)}>{children}</dl>
  )
}

interface FactProps {
  term: TermKey
  value: ReactNode
  /** Under the value: a distance, a unit, a few words. */
  note?: ReactNode
  /** A warning about this value, right under it so that "this level" has one meaning. */
  warning?: string | null
  tone?: FactTone
  /** The name, when it is not the term's own ("Invalid below", "Target 1"). */
  label?: string
  /** The card's third line; without it, the name with the value and the note. */
  live?: ReactNode
}

/** The normal way to show a number: its name with a hint, the value and a note. Inside `FactGrid`. */
export function Fact({ term, value, note, warning, tone, label, live }: FactProps) {
  const name = label ?? termLabel(term)
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <dt className="relative text-xs text-muted-foreground">
        <Hint
          term={term}
          flow
          live={
            live ?? (
              <>
                <Said>{name}</Said>{' '}
                <span className="price text-foreground">
                  <Said>{value}</Said>
                </span>
                {note && (
                  <>
                    {' · '}
                    <Said>{note}</Said>
                  </>
                )}
              </>
            )
          }
        >
          {name}
        </Hint>
      </dt>
      <dd className={cn('price text-base break-words', tone && TONE[tone])}>
        <Said>{value}</Said>
      </dd>
      {note && (
        <dd className="text-xs break-words text-muted-foreground">
          <Said>{note}</Said>
        </dd>
      )}
      {warning && <dd className="text-sm text-warning">{warning}</dd>}
    </div>
  )
}
