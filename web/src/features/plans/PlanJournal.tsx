import { Loader2 } from 'lucide-react'
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useDismissPlan, useJournalPlan } from '@/features/plans/api'
import {
  ACTION_LABELS,
  actionsFor,
  journalBody,
  journalLabels,
  nearEdge,
  NOTES_MAX,
  type JournalMode,
  type PlanAction,
} from '@/features/plans/format'
import { errorMessage } from '@/features/settings/messages'
import { formatClock, formatPrice } from '@/lib/format'
import type { Plan } from '@/lib/plans'

export function JournalHistory({ plan, decimals }: { plan: Plan; decimals: number }) {
  if (plan.journal.length === 0) {
    return <p className="text-sm text-muted-foreground">No journal entries yet.</p>
  }
  return (
    <ol className="flex flex-col gap-2">
      {journalLabels(plan.journal, decimals).map((j) => (
        <li key={j.id} className="border-l-2 pl-2 text-sm">
          <p className="flex flex-wrap items-baseline gap-x-2">
            <span className="price">{j.label}</span>
            <time dateTime={j.created_at} className="text-xs text-muted-foreground">
              {formatClock(j.created_at)}
            </time>
          </p>
          {j.notes && <p className="break-words whitespace-pre-wrap">{j.notes}</p>}
        </li>
      ))}
    </ol>
  )
}

/** The history, behind a toggle that says how many entries it holds. */
export function PlanJournal({
  plan,
  decimals,
  initialOpen,
}: {
  plan: Plan
  decimals: number
  initialOpen: boolean
}) {
  const [open, setOpen] = useState(initialOpen)
  const id = useId()
  return (
    <section className="flex flex-col gap-2">
      <Button
        variant="ghost"
        size="xs"
        className="-ml-2 self-start"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((v) => !v)}
      >
        Journal ({plan.journal.length})
      </Button>
      <div id={id} hidden={!open}>
        <JournalHistory plan={plan} decimals={decimals} />
      </div>
    </section>
  )
}

function doneMessage(mode: PlanAction, status: Plan['status']): string {
  if (mode === 'dismiss') return 'Dismissed. It will not be proposed again.'
  if (mode === 'take') return 'Marked taken.'
  if (mode === 'exit' && status === 'closed') return 'Exit logged: the plan is closed.'
  return 'Saved to the journal.'
}

/**
 * The plan's buttons and, under them, the inline journal form or dismiss confirmation (inline,
 * because the card may already sit in the phone's sheet). `children` are buttons shown first.
 */
export function PlanActions({
  plan,
  decimals,
  onStatusChange,
  initialAction,
  children,
}: {
  plan: Plan
  decimals: number
  onStatusChange?: (plan: Plan, message: string) => void
  /** Opens a form or the confirmation on mount, for stories and tests. */
  initialAction?: PlanAction
  children?: ReactNode
}) {
  const [chosen, setChosen] = useState<PlanAction | null>(initialAction ?? null)
  const [done, setDone] = useState<string | null>(null)
  const dismiss = useDismissPlan()
  const journal = useJournalPlan()
  const actions = actionsFor(plan.status)
  // A status that changed under the open form (a live event) closes it.
  const open = chosen !== null && actions.includes(chosen) ? chosen : null

  const buttons = useRef(new Map<PlanAction, HTMLButtonElement>())
  const status = useRef<HTMLParagraphElement>(null)
  const returnTo = useRef<PlanAction | null>(null)
  useEffect(() => {
    const from = returnTo.current
    if (from === null || open !== null) return
    returnTo.current = null
    // Only when focus was lost with the form: the screen may have moved it to its heading.
    if (document.activeElement && document.activeElement !== document.body) return
    ;(buttons.current.get(from) ?? status.current)?.focus()
  }, [open, done])

  const toggle = (action: PlanAction) => {
    dismiss.reset()
    journal.reset()
    setDone(null)
    setChosen(open === action ? null : action)
  }
  const close = () => {
    returnTo.current = open
    dismiss.reset()
    journal.reset()
    setChosen(null)
  }
  const succeeded = (mode: PlanAction) => (next: Plan) => {
    const message = doneMessage(mode, next.status)
    returnTo.current = mode
    setChosen(null)
    setDone(message)
    onStatusChange?.(next, message)
  }
  const error = dismiss.error ?? journal.error

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        {children}
        {actions.map((action) => (
          <Button
            key={action}
            ref={(node) => {
              if (node) buttons.current.set(action, node)
              else buttons.current.delete(action)
            }}
            size="sm"
            variant={action === 'dismiss' ? 'ghost' : 'outline'}
            aria-expanded={open === action}
            onClick={() => toggle(action)}
          >
            {ACTION_LABELS[action]}
          </Button>
        ))}
      </div>
      {open === 'dismiss' && (
        <DismissConfirm
          pending={dismiss.isPending}
          onConfirm={() => dismiss.mutate(plan.id, { onSuccess: succeeded('dismiss') })}
          onCancel={close}
        />
      )}
      {open !== null && open !== 'dismiss' && (
        <JournalForm
          key={open}
          plan={plan}
          mode={open}
          decimals={decimals}
          pending={journal.isPending}
          onSave={(body) => journal.mutate({ id: plan.id, body }, { onSuccess: succeeded(open) })}
          onCancel={close}
        />
      )}
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(error)}
        </p>
      )}
      {done !== null && (
        <p
          ref={status}
          tabIndex={-1}
          role="status"
          className="text-sm text-muted-foreground outline-none"
        >
          {done}
        </p>
      )}
    </div>
  )
}

function DismissConfirm({
  pending,
  onConfirm,
  onCancel,
}: {
  pending: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  const id = useId()
  const keep = useRef<HTMLButtonElement>(null)
  useEffect(() => keep.current?.focus(), [])
  return (
    <div
      role="group"
      aria-labelledby={id}
      className="flex flex-wrap items-center gap-2 rounded-lg border p-2"
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation()
          onCancel()
        }
      }}
    >
      <p id={id} className="text-sm">
        Dismiss this plan? It will not be proposed again.
      </p>
      <Button size="sm" variant="destructive" disabled={pending} onClick={onConfirm}>
        {pending && <Loader2 aria-hidden className="animate-spin" />}
        Dismiss plan
      </Button>
      <Button ref={keep} size="sm" variant="outline" onClick={onCancel}>
        Keep
      </Button>
    </div>
  )
}

function JournalForm({
  plan,
  mode,
  decimals,
  pending,
  onSave,
  onCancel,
}: {
  plan: Plan
  mode: JournalMode
  decimals: number
  pending: boolean
  onSave: (body: Extract<ReturnType<typeof journalBody>, { ok: true }>['body']) => void
  onCancel: () => void
}) {
  const id = useId()
  const [price, setPrice] = useState('')
  const [notes, setNotes] = useState('')
  const [problem, setProblem] = useState<{ field: 'price' | 'notes'; message: string } | null>(null)
  const form = useRef<HTMLFormElement>(null)
  useEffect(() => form.current?.querySelector<HTMLElement>('input, textarea')?.focus(), [])

  const exit = mode === 'exit'
  const firstTarget = plan.targets[0]
  const suggested = exit
    ? firstTarget && nearEdge(firstTarget.zone, plan.side)
    : plan.entry.price.perp
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (pending) return
    const result = journalBody(mode, plan.status, { price, notes })
    if (!result.ok) {
      setProblem(result)
      return
    }
    setProblem(null)
    onSave(result.body)
  }
  const errorFor = (field: 'price' | 'notes') =>
    problem?.field === field ? (
      <p id={`${id}-${field}-error`} className="text-xs text-destructive">
        {problem.message}
      </p>
    ) : null
  const invalid = (field: 'price' | 'notes') => ({
    'aria-invalid': problem?.field === field ? true : undefined,
    'aria-describedby': problem?.field === field ? `${id}-${field}-error` : `${id}-${field}-hint`,
  })

  return (
    <form
      ref={form}
      noValidate
      aria-label={ACTION_LABELS[mode]}
      className="flex flex-col gap-2 rounded-lg border p-2"
      onSubmit={submit}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation()
          onCancel()
        }
      }}
    >
      {mode !== 'note' && (
        <div className="flex flex-col gap-1">
          <Label htmlFor={`${id}-price`}>{exit ? 'Exit' : 'Fill'} price (perpetual)</Label>
          <Input
            id={`${id}-price`}
            inputMode="decimal"
            autoComplete="off"
            className="price"
            placeholder={suggested === undefined ? undefined : formatPrice(suggested, decimals)}
            value={price}
            onChange={(e) => setPrice(e.target.value)}
            {...invalid('price')}
          />
          {mode === 'take' && (
            <p id={`${id}-price-hint`} className="text-xs text-muted-foreground">
              Optional
            </p>
          )}
          {errorFor('price')}
        </div>
      )}
      <div className="flex flex-col gap-1">
        <Label htmlFor={`${id}-notes`}>Notes</Label>
        <Textarea
          id={`${id}-notes`}
          maxLength={NOTES_MAX}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          {...invalid('notes')}
        />
        <p id={`${id}-notes-hint`} className="text-xs text-muted-foreground">
          {mode !== 'note' && 'Optional · '}
          {(NOTES_MAX - notes.length).toLocaleString('en-US')} characters left
        </p>
        {errorFor('notes')}
      </div>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={pending}>
          {pending && <Loader2 aria-hidden className="animate-spin" />}
          Save
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  )
}
