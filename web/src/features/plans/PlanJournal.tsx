import { Loader2 } from 'lucide-react'
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
  type RefObject,
} from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { notReloaded, useDismissPlan, useJournalPlan } from '@/features/plans/api'
import {
  ACTION_LABELS,
  actionsFor,
  coinsOf,
  FAR_FROM_ENTRY,
  formatExactPrice,
  journalBody,
  journalLabels,
  nearEdge,
  NOTES_MAX,
  parsePrice,
  priceProblem,
  type JournalMode,
  type PlanAction,
} from '@/features/plans/format'
import { useMatches } from '@/features/matches/queries'
import { errorMessage } from '@/features/settings/messages'
import { ApiError } from '@/lib/api'
import { formatClock, formatPrice } from '@/lib/format'
import type { JournalIn, Plan } from '@/lib/plans'
import { useJournalDrafts, type JournalDraft } from '@/stores/journalDrafts'
import { useMatchReview } from '@/stores/matchReview'

/** Where the focus goes after a form: the button of an action, or the "Saved" line. */
type ReturnTarget = PlanAction | 'saved'

// While a request runs, buttons are `aria-disabled`, not `disabled`: a disabled button loses the
// focus to the page.
const BUSY = 'aria-disabled:opacity-50'

/** The API's sentence, or, when no clear answer came, that the write may have happened. */
function failureText(error: Error, dismissing: boolean): string {
  if (error instanceof ApiError && error.status < 500) return errorMessage(error)
  const done = dismissing ? 'the plan may have been dismissed' : 'this may have been saved'
  const lost = `No clear answer came from the server, so ${done}.`
  if (dismissing) {
    return notReloaded.has(error)
      ? `${lost} It could not be reloaded: reload the page and check the plan before trying again.`
      : `${lost} Check the plan above before trying again.`
  }
  // The form keeps its key while the content is the same, so the API stores it once.
  const safe = `${lost} Saving again while this form is open is safe: the same entry is stored once.`
  return notReloaded.has(error)
    ? `${safe} It could not be reloaded: reload the page to check the journal.`
    : safe
}

/** What happened to a plan under an open form. */
function changedText(status: Plan['status']): string {
  const what = {
    proposed: 'changed',
    armed: 'was armed',
    taken: 'was marked taken',
    closed: 'was closed',
    expired: 'expired',
    dismissed: 'was dismissed',
  }[status]
  return `This plan ${what} while you were writing.`
}

export function JournalHistory({ plan, decimals }: { plan: Plan; decimals: number }) {
  const match = useMatches().data?.matches.find((m) => m.plan_id === plan.id)
  if (plan.journal.length === 0) {
    return <p className="text-sm text-muted-foreground">No journal entries yet.</p>
  }
  return (
    <ol className="flex flex-col gap-2">
      {journalLabels(plan.journal, decimals, plan.side).map((j) => (
        <li key={j.id} className="border-l-2 pl-2 text-sm">
          <p className="flex flex-wrap items-baseline gap-x-2">
            <span className="price">{j.label}</span>
            <time dateTime={j.created_at} className="text-xs text-muted-foreground">
              {formatClock(j.created_at)}
            </time>
          </p>
          {j.notes && <p className="break-words whitespace-pre-wrap">{j.notes}</p>}
          {j.from_fills && (
            <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
              From your Bybit fills
              {match && (
                <Button
                  variant="ghost"
                  size="xs"
                  onClick={() => useMatchReview.getState().open(match)}
                >
                  Change the match
                </Button>
              )}
            </p>
          )}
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
  onFormChange,
  children,
}: {
  plan: Plan
  decimals: number
  onStatusChange?: (plan: Plan, message: string) => void
  /**
   * A form or the confirmation opened or closed: the list keeps the card meanwhile. `endedHere`:
   * it closed by something done on this card, or took the focus of this card with it.
   */
  onFormChange?: (plan: Plan, open: boolean, endedHere: boolean) => void
  children?: ReactNode
}) {
  // What this card opened. A journal form's values are in `useJournalDrafts`, so it comes back open
  // after the card was unmounted (a turned phone, a resized window); the confirmation does not.
  const [chosen, setChosen] = useState<PlanAction | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const dismiss = useDismissPlan()
  const journal = useJournalPlan()
  const draft = useJournalDrafts((s) => s.drafts[plan.id])
  // Two cards of one plan show one entry: only the one that sent or asked announces.
  const card = useId()
  const announces = draft?.by === null || draft?.by === card
  useEffect(
    () => () => {
      const { drafts, edit } = useJournalDrafts.getState()
      if (drafts[plan.id]?.by === card) edit(plan.id, { by: null })
    },
    [plan.id, card],
  )
  const actions = actionsFor(plan.status)
  // A status that changes under the open form (a live event) leaves it open, so nothing typed is
  // lost; a line says what happened.
  const open: PlanAction | null = chosen === 'dismiss' ? 'dismiss' : (draft?.mode ?? null)
  // Another card of this plan can end or replace the form this one opened. Forget it, or a later
  // entry would take the focus here too.
  if (chosen !== null && chosen !== 'dismiss' && draft?.mode !== chosen) setChosen(null)
  const [openedStatus, setOpenedStatus] = useState(plan.status)
  const since = open === 'dismiss' ? openedStatus : draft?.status
  const pending = dismiss.isPending || draft?.sending === true
  // A new entry, wherever it was opened, is not the one that was saved.
  if (open !== null && done !== null) setDone(null)
  // `isPending` arrives a render late, so a double click would send twice: these are read at once.
  const inFlight = useRef(false)
  const busy = () =>
    inFlight.current || useJournalDrafts.getState().drafts[plan.id]?.sending === true
  const release = () => {
    inFlight.current = false
  }
  const once = (send: () => void) => {
    if (busy()) return
    inFlight.current = true
    send()
  }

  const buttons = useRef(new Map<PlanAction, HTMLButtonElement>())
  const status = useRef<HTMLParagraphElement>(null)
  const returnTo = useRef<ReturnTarget | null>(null)
  const root = useRef<HTMLDivElement>(null)
  // The member may have gone on to another card of this plan while the request ran.
  const holdsFocus = () => {
    const at = document.activeElement
    return !at || at === document.body || (root.current?.closest('article')?.contains(at) ?? false)
  }
  // From here, not from the buttons: a form also opens with the card (a kept draft) and closes when
  // another card, or a request from before the card came back, ends it. Before the effect below, so
  // that the list has moved the focus when a card is about to leave.
  const reported = useRef(false)
  useEffect(() => {
    const now = open !== null
    if (now === reported.current) return
    reported.current = now
    onFormChange?.(plan, now, returnTo.current !== null)
  })
  useEffect(() => {
    const from = returnTo.current
    if (from === null) return
    // Spent even if a form still shows (another card's, under the question just closed).
    returnTo.current = null
    // Only when focus was lost with the form: the screen may have moved it to its heading.
    if (document.activeElement && document.activeElement !== document.body) return
    const fallback = buttons.current.values().next().value
    const button = from === 'saved' ? undefined : buttons.current.get(from)
    ;(button ?? status.current ?? fallback)?.focus()
  }, [open, done])

  const toggle = (action: PlanAction) => {
    if (busy()) return
    const next = open === action ? null : action
    if (next === null) returnTo.current = open
    dismiss.reset()
    setDone(null)
    setOpenedStatus(plan.status)
    setChosen(next)
    const { drafts, start, drop } = useJournalDrafts.getState()
    if (next === null || next === 'dismiss') {
      // Closing the confirmation must not take away a form opened on another card of this plan.
      if (open !== 'dismiss') drop(plan.id)
      // Nor does opening the form that another card has open empty it.
    } else if (drafts[plan.id]?.mode !== next) start(plan.id, next, plan.status)
  }
  const close = () => {
    if (busy()) return
    returnTo.current = open
    dismiss.reset()
    setChosen(null)
    if (open !== 'dismiss') useJournalDrafts.getState().drop(plan.id)
  }
  const succeeded = (mode: PlanAction, next: Plan) => {
    const message = doneMessage(mode, next.status)
    // The plan this card shows may still have the button that the new status takes away.
    if (holdsFocus()) returnTo.current = actionsFor(next.status).includes(mode) ? mode : 'saved'
    setChosen(null)
    setDone(message)
    onStatusChange?.(next, message)
  }
  const send = (mode: JournalMode, body: JournalIn, sent: { content: string; key: string }) => {
    if (busy()) return
    const { edit, settle } = useJournalDrafts.getState()
    edit(plan.id, { sent, sending: true, error: null, by: card })
    // Not `mutate` with callbacks: those are skipped once the card is unmounted, and the draft has
    // to hear the answer all the same.
    void journal.mutateAsync({ id: plan.id, body, key: sent.key }).then(
      (next) => {
        // Both in one go: the card renders once, with the form gone and "Saved" to focus.
        settle(plan.id, sent.key)
        succeeded(mode, next)
      },
      (error: Error) => settle(plan.id, sent.key, error),
    )
  }
  const error = open === 'dismiss' ? dismiss.error : (draft?.error ?? null)

  return (
    <div ref={root} className="flex flex-col gap-2" data-busy={pending || undefined}>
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
            aria-disabled={pending || undefined}
            className={BUSY}
            onClick={() => toggle(action)}
          >
            {ACTION_LABELS[action]}
          </Button>
        ))}
      </div>
      {open !== null && plan.status !== since && (
        <p role="status" className="text-sm text-warning">
          {changedText(plan.status)}
        </p>
      )}
      {open === 'dismiss' && (
        <DismissConfirm
          pending={pending}
          dismissing={dismiss.isPending}
          onConfirm={() =>
            once(() =>
              dismiss.mutate(plan.id, {
                onSuccess: (next) => succeeded('dismiss', next),
                onSettled: release,
              }),
            )
          }
          onCancel={close}
        />
      )}
      {open !== 'dismiss' && draft && (
        <JournalForm
          key={draft.mode}
          plan={plan}
          draft={draft}
          decimals={decimals}
          takeFocus={chosen === draft.mode}
          returnTo={returnTo}
          announces={announces}
          onAsk={(asked) => useJournalDrafts.getState().edit(plan.id, { asked, by: card })}
          onSend={(body, sent) => send(draft.mode, body, sent)}
          onCancel={close}
        />
      )}
      {error && (
        <p
          role={open === 'dismiss' || announces ? 'alert' : undefined}
          className="text-sm text-destructive"
        >
          {failureText(error, open === 'dismiss')}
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
  dismissing,
  onConfirm,
  onCancel,
}: {
  /** A request for this plan runs, this one or an entry sent from another card. */
  pending: boolean
  dismissing: boolean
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
      data-inline-form
      className="flex flex-wrap items-center gap-2 rounded-lg border p-2"
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation()
          if (!pending) onCancel()
        }
      }}
    >
      <p id={id} className="text-sm">
        Dismiss this plan? It will not be proposed again.
      </p>
      <Button
        size="sm"
        variant="destructive"
        className={BUSY}
        aria-disabled={pending || undefined}
        onClick={onConfirm}
      >
        {dismissing && <Loader2 aria-hidden className="animate-spin" />}
        Dismiss plan
      </Button>
      <Button
        ref={keep}
        size="sm"
        variant="outline"
        className={BUSY}
        aria-disabled={pending || undefined}
        onClick={onCancel}
      >
        Keep
      </Button>
    </div>
  )
}

function JournalForm({
  plan,
  draft,
  decimals,
  takeFocus,
  returnTo,
  announces,
  onAsk,
  onSend,
  onCancel,
}: {
  plan: Plan
  draft: JournalDraft
  decimals: number
  /** Opened by this card's button, not brought back with a kept draft. */
  takeFocus: boolean
  /** Set when the form goes while it holds the focus, whoever ended it. */
  returnTo: RefObject<ReturnTarget | null>
  announces: boolean
  onAsk: (price: string) => void
  onSend: (body: JournalIn, sent: { content: string; key: string }) => void
  onCancel: () => void
}) {
  const id = useId()
  const { mode, price, notes, asked, sending: pending } = draft
  const edit = (change: Partial<JournalDraft>) => useJournalDrafts.getState().edit(plan.id, change)
  const [problem, setProblem] = useState<{ field: 'price' | 'notes'; message: string } | null>(null)
  const form = useRef<HTMLFormElement>(null)
  const parsed = mode === 'note' ? null : parsePrice(price)
  const typed = parsed !== null && priceProblem(parsed) === null ? parsed : null
  const entry = plan.entry.price.perp
  const away = typed === null ? 0 : Math.abs(typed - entry) / entry
  const confirming = asked === price && away > FAR_FROM_ENTRY
  useEffect(() => {
    if (takeFocus) form.current?.querySelector<HTMLElement>('input, textarea')?.focus()
  }, [takeFocus])
  // A layout effect's cleanup still finds the form in the page.
  useLayoutEffect(() => {
    const node = form.current
    return () => {
      // Whoever ended it did not say where to: a note's button is there in every status.
      if (node?.contains(document.activeElement)) returnTo.current ??= 'note'
    }
  }, [returnTo])

  const exit = mode === 'exit'
  const firstTarget = plan.targets[0]
  const suggested = exit
    ? firstTarget && nearEdge(firstTarget.zone, plan.side)
    : plan.entry.price.perp
  const save = (confirmed: boolean) => {
    if (pending) return
    const result = journalBody(mode, plan.status, { price, notes })
    if (!result.ok) {
      setProblem(result)
      return
    }
    setProblem(null)
    if (away > FAR_FROM_ENTRY && !confirmed) {
      // Only the confirmation's own button saves it: a repeated Enter or click does not.
      onAsk(price)
      return
    }
    // The same entry goes again under its key; an edited one is a new entry. `taken` is left out:
    // a note's follows the plan's status, which can change while the answer is missing.
    const { body } = result
    const content = JSON.stringify([body.fill_price, body.exit_price, body.notes])
    const sent =
      draft.sent?.content === content ? draft.sent : { content, key: crypto.randomUUID() }
    onSend(body, sent)
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    save(false)
  }
  const errorFor = (field: 'price' | 'notes') =>
    problem?.field === field ? (
      <p id={`${id}-${field}-error`} className="text-xs text-destructive">
        {problem.message}
      </p>
    ) : null
  const invalid = (field: 'price' | 'notes') => {
    // Only hints that are rendered: fill and exit prices have no "Optional" line.
    const hints = [
      field === 'notes' || mode === 'take' ? `${id}-${field}-hint` : null,
      field === 'price' && typed !== null ? `${id}-saved` : null,
    ].filter(Boolean)
    return {
      'aria-invalid': problem?.field === field ? true : undefined,
      'aria-describedby':
        problem?.field === field ? `${id}-${field}-error` : hints.join(' ') || undefined,
    }
  }

  return (
    <form
      ref={form}
      noValidate
      aria-label={ACTION_LABELS[mode]}
      data-inline-form
      className="flex flex-col gap-2 rounded-lg border p-2"
      onSubmit={submit}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation()
          if (!pending) onCancel()
        }
      }}
    >
      {mode !== 'note' && (
        <div className="flex flex-col gap-1">
          <Label htmlFor={`${id}-price`}>
            {(plan.side === 'long') === exit ? 'Price you sold at' : 'Price you paid'}, on the
            perpetual
          </Label>
          <div className="relative">
            <Input
              id={`${id}-price`}
              inputMode="decimal"
              autoComplete="off"
              className="price pr-14"
              placeholder={suggested === undefined ? undefined : formatPrice(suggested, decimals)}
              value={price}
              readOnly={pending}
              onChange={(e) => edit({ price: e.target.value })}
              {...invalid('price')}
            />
            <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-xs text-muted-foreground">
              {coinsOf(plan.instrument).quote}
            </span>
          </div>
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
          readOnly={pending}
          onChange={(e) => edit({ notes: e.target.value })}
          {...invalid('notes')}
        />
        <p id={`${id}-notes-hint`} className="text-xs text-muted-foreground">
          {mode !== 'note' && 'Optional · '}
          {(NOTES_MAX - notes.length).toLocaleString('en-US')} characters left
        </p>
        {errorFor('notes')}
      </div>
      {confirming && typed !== null && (
        <div role={announces ? 'alert' : undefined} className="flex flex-col gap-2 text-sm">
          <p>
            <span className="price">{formatExactPrice(typed, decimals)}</span> is{' '}
            {Math.round(away * 100)}% from the plan’s entry of{' '}
            <span className="price">{formatPrice(entry, decimals)}</span>. A journal entry cannot be
            changed.
          </p>
          <Button
            type="button"
            size="sm"
            variant="destructive"
            className={`self-start ${BUSY}`}
            aria-disabled={pending || undefined}
            onClick={() => save(true)}
          >
            Save {formatExactPrice(typed, decimals)} anyway
          </Button>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" className={BUSY} aria-disabled={pending || undefined}>
          {pending && <Loader2 aria-hidden className="animate-spin" />}
          Save
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className={BUSY}
          aria-disabled={pending || undefined}
          onClick={onCancel}
        >
          Cancel
        </Button>
        {typed !== null && (
          <p id={`${id}-saved`} className="text-xs text-muted-foreground">
            Saves <span className="price">{formatExactPrice(typed, decimals)}</span>
          </p>
        )}
      </div>
    </form>
  )
}
