import { ChevronRight } from 'lucide-react'
import { useId, type ReactNode } from 'react'

import { Hint } from '@/components/Hint'
import { useFolds } from '@/components/foldStore'
import { Said } from '@/components/Said'
import type { TermKey } from '@/features/help/terms'
import { cn } from '@/lib/utils'

interface FoldProps {
  /** The same id remembers the same choice: name the kind of fold ("plan-targets"). */
  id: string
  title: string
  /** The main value, shown while the fold is closed. */
  summary?: ReactNode
  /** As it starts in the Pro view; "closed" also where it is closed in both views. */
  pro?: 'open' | 'closed'
  /** For a title that is a term: adds its hint. */
  term?: TermKey
  /** Stays in sight under the line whether the fold is open or not. */
  warning?: ReactNode
  children: ReactNode
  className?: string
}

/**
 * A line with a title and its main value; one press opens it. The children unmount when it is
 * closed, so what a person typed into a form in there must live in a store. A warning goes into
 * `warning`, never into the children.
 */
export function Fold({
  id,
  title,
  summary,
  pro = 'open',
  term,
  warning,
  children,
  className,
}: FoldProps) {
  const chosen = useFolds((s) => s[id])
  // Every fold starts as in Pro until there is a Simple view.
  const open = chosen ?? pro === 'open'
  const body = useId()
  return (
    <div className={cn('border-t', className)}>
      <div className="flex items-center gap-2">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={body}
          onClick={() => useFolds.setState({ [id]: !open })}
          className="flex min-h-11 min-w-0 flex-1 items-center gap-2 rounded-md py-2 text-left text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <ChevronRight
            aria-hidden
            className={cn('size-4 shrink-0 text-muted-foreground', open && 'rotate-90')}
          />
          <span className="font-medium">
            <Said>{title}</Said>
          </span>
          {!open && summary && (
            <span className="ml-auto min-w-0 text-right text-muted-foreground">
              <Said>{summary}</Said>
            </span>
          )}
        </button>
        {term && <Hint term={term} name={title} bare />}
      </div>
      {warning && <div className="pb-2">{warning}</div>}
      <div id={body} hidden={!open} className="pb-3">
        {open && children}
      </div>
    </div>
  )
}
