import { useQueryClient } from '@tanstack/react-query'
import { Loader2 } from 'lucide-react'
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type RefObject,
} from 'react'

import { Button } from '@/components/ui/button'
import { DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useInstruments } from '@/features/instruments/instruments'
import { OldAccountNote } from '@/features/matches/OldAccountNote'
import { matchKeys, useMatches } from '@/features/matches/queries'
import { symbolOfMatch } from '@/features/matches/text'
import { usePlan } from '@/features/plans/api'
import {
  decimalsOf,
  formatExactPrice,
  NOTES_MAX,
  parsePrice,
  priceProblem,
} from '@/features/plans/format'
import { ApiError } from '@/lib/api'
import type { Match, MatchChanged, MatchIn, Matches } from '@/lib/matches'
import {
  average,
  canLeaveOut,
  changesSince,
  check,
  draftFor,
  fieldText,
  isStored,
  latestOf,
  matchBody,
  notesFor,
  orderProblem,
  ordersOf,
  prefill,
  removesMatch,
  savedMatch,
  shownPrice,
  storedFor,
  storedOf,
  tickedOrders,
  toggleOrder,
  type Choice,
  type TypedNotes,
} from './draft'
import {
  arrivedText,
  closedByHandText,
  effectText,
  failureOf,
  formDescription,
  formTitle,
  heldFills,
  leftOutArrivedText,
  linksText,
} from './messages'
import { OrderList } from './OrderList'
import { PlanChoice } from './PlanChoice'
import { useSetMatch } from './useSetMatch'

// While a request runs, buttons are `aria-disabled`, not `disabled`: a disabled button loses the
// focus to the page.
const BUSY = 'aria-disabled:opacity-50'

export interface Saved {
  answer: MatchChanged
  saved: Match
  sent: MatchIn
  /** The fills offered that the member left out. */
  declined: ReadonlySet<string>
  /** What was typed: "none of my plans" sends none of it. */
  typed: Typed
}

export interface Typed {
  fill?: string
  exit?: string
  notes?: TypedNotes
}

/** What keeps the dialog from closing: a request that runs, or (by a click outside) an edit. */
export interface Guard {
  busy: boolean
  dirty: boolean
}

interface Props {
  match: Match
  guardRef: RefObject<Guard>
  titleRef: RefObject<HTMLHeadingElement | null>
  /** Another copy of the same match, keeping what was typed and chosen. */
  onUpdate: (match: Match) => void
  /** Another copy, with nothing chosen. What was typed stays. */
  onRestart: (match: Match, typed: Typed) => void
  /** What was typed before the copy was read again. */
  initialTyped: Typed
  /** Fills the member left out when they last saved: they have not "arrived". */
  declined: ReadonlySet<string>
  onSaved: (result: Saved) => void
  onClose: () => void
}

export function MatchForm({
  match,
  guardRef,
  titleRef,
  onUpdate,
  onRestart,
  onSaved,
  onClose,
  initialTyped,
  declined,
}: Props) {
  const id = useId()
  const client = useQueryClient()
  const instruments = useInstruments().data
  const { data } = useMatches({ watch: true })
  const all = data?.matches ?? []
  const none = data?.none ?? []
  const set = useSetMatch()

  const [chosen, setChosen] = useState<Choice | undefined>(match.plan_id ?? undefined)
  const [leftOut, setLeftOut] = useState<ReadonlySet<string>>(new Set<string>())
  const [typed, setTyped] = useState<Typed>(initialTyped)
  // The chosen plan's own match, as it was when the plan was chosen: its fills do not grow unseen.
  const [heldCopy, setHeldCopy] = useState<Match | null>(null)
  const [sentCopy, setSentCopy] = useState<Match | null>(null)
  const [problem, setProblem] = useState<{
    field: 'orders' | 'fill' | 'exit' | 'plan'
    message: string
  } | null>(null)
  // `isPending` arrives a render late, so a double click would send twice: this is set at once.
  const inFlight = useRef(false)
  const formRef = useRef<HTMLFormElement>(null)
  const lossesRef = useRef<HTMLDivElement>(null)
  const shown = useRef(true)
  useEffect(() => {
    shown.current = true
    return () => void (shown.current = false)
  }, [])
  // While the list is read again, what is typed would be lost.
  const [reading, setReading] = useState(false)

  const choice: Choice = chosen ?? null
  const draft = draftFor(match, choice, leftOut, heldCopy ? [heldCopy] : [])
  const ticked = tickedOrders(match, choice, leftOut)
  const lookup = usePlan(choice === null ? null : String(choice))
  const picked = lookup.plan
  const ownLookup = usePlan(match.plan_id === null ? null : String(match.plan_id))
  const own = ownLookup.plan
  const plan = (id: number) => (id === choice ? picked : id === match.plan_id ? own : undefined)
  const decimals = decimalsOf(match.instrument, instruments)
  const symbol = symbolOfMatch(match)
  const price = (value: number) => formatExactPrice(shownPrice(value, decimals), decimals)
  const asField = (value: number) => fieldText(shownPrice(value, decimals))

  const stored = choice === null ? null : storedOf(choice, all, picked)
  const start = prefill(match, choice, draft, stored)
  const fillText = typed.fill ?? asField(start.fill)
  const exitText = typed.exit ?? (start.exit === null ? '' : asField(start.exit))
  // With no exit at Bybit, the field may be emptied: the journal then loses its price.
  const exitDropped = draft.exit.length === 0 && exitText.trim() === ''
  const showExit = draft.exit.length > 0 || start.exit !== null
  const sending = { ...draft, fillPrice: start.fill, exitPrice: exitDropped ? null : start.exit }
  const theirs = (choice === match.plan_id ? match.notes : stored?.notes) ?? ''
  const notes = notesFor(match, choice, theirs, typed.notes)
  const form = {
    fillPrice: parsePrice(fillText) ?? NaN,
    exitPrice: showExit && !exitDropped ? parsePrice(exitText) : null,
    notes: notes.trim(),
  }
  const checked = check({
    match,
    choice: chosen,
    draft,
    all: data ? all : [match],
    none,
    plan,
    heldAt: heldCopy,
    sentBefore: sentCopy,
    form,
    decimals,
  })
  const { losses } = checked
  // While the member's own save runs, the list may already show it.
  const block = set.isPending ? null : checked.block
  const closedByHand = block === 'closedByHand'
  // Sending would overwrite what is stored: it is read first.
  const unread = block === 'saved' || block === 'changed'

  const pending = set.isPending
  const busy = pending || reading
  const dirty =
    chosen !== (match.plan_id ?? undefined) || leftOut.size > 0 || Object.keys(typed).length > 0
  useLayoutEffect(() => {
    // Only a save keeps the dialog open: reading the list again may be given up.
    guardRef.current = { busy: pending, dirty }
  }, [guardRef, pending, dirty])
  // Not a layout effect: the opener has to be remembered before the focus moves in.
  useEffect(() => titleRef.current?.focus(), [titleRef])

  const failure = set.error ? failureOf(set.error) : null
  // A "none" copy can be corrected although no list holds it any more.
  const latest = latestOf(match, all, none) ?? (match.state === 'none' ? match : null)
  const changes = !busy && data && failure?.next !== 'refresh' ? changesSince(match, all) : null
  const stale = unread || !!changes?.gone
  const arrived = changes?.fills.filter((f) => !declined.has(f.exec_id)) ?? []
  const leftBefore = changes?.fills.filter((f) => declined.has(f.exec_id)) ?? []

  const edit = (change: () => void) => {
    if (inFlight.current) return
    setProblem(null)
    // A list to read again stays said until it is read.
    if (failure?.next === 'stay') set.reset()
    change()
  }
  const toggle = (order: string) =>
    edit(() => {
      const next = toggleOrder(match, choice, leftOut, order)
      if ('problem' in next) setProblem({ field: 'orders', message: next.problem })
      else setLeftOut(next.leftOut)
    })

  const showKnown = async (keep: Typed) => {
    if (inFlight.current) return
    inFlight.current = true
    setReading(true)
    await client.refetchQueries({ queryKey: matchKeys.list })
    inFlight.current = false
    setReading(false)
    if (!shown.current) return
    const list = client.getQueryData<Matches>(matchKeys.list)
    const next =
      latestOf(match, list?.matches ?? [], list?.none) ?? (match.state === 'none' ? match : null)
    if (next) onRestart(next, keep)
    else onClose()
  }

  const readPrice = (field: 'fill' | 'exit', text: string): number | null => {
    const value = parsePrice(text)
    const message = value === null ? 'Enter a price above 0' : priceProblem(value)
    if (!message) return value
    setProblem({ field, message })
    return null
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (inFlight.current || failure?.next === 'close' || failure?.next === 'refresh') return
    if (unread) return
    if (chosen === undefined) {
      setProblem({ field: 'plan', message: 'Choose a plan.' })
      return
    }
    const orders = orderProblem(match, chosen, ticked)
    if (orders) {
      setProblem({ field: 'orders', message: orders })
      return
    }
    // A plan that loses its match is read too: its journal may hold prices the list does not.
    const leaves = chosen !== match.plan_id && isStored(match) && draft.entry.some((f) => f.linked)
    if (leaves && !own) {
      ownLookup.retry()
      setProblem({ field: 'plan', message: `Plan #${match.plan_id} is not loaded yet. Try again.` })
      return
    }
    let fillPrice = draft.fillPrice
    let exitPrice = draft.exitPrice
    if (chosen !== null) {
      if (closedByHand) return
      // Without the plan it is not known what confirming would replace.
      if (!picked) {
        lookup.retry()
        setProblem({ field: 'plan', message: `Plan #${chosen} is not loaded yet. Try again.` })
        return
      }
      const fill = readPrice('fill', fillText)
      if (fill === null) return
      fillPrice = fill
      exitPrice = null
      if (showExit && !exitDropped) {
        exitPrice = readPrice('exit', exitText)
        if (exitPrice === null) return
      }
    }
    setProblem(null)
    const values = { fillPrice, exitPrice, notes }
    const sent = matchBody(draft, chosen, values)
    const saved = savedMatch(match, draft, chosen, values)
    inFlight.current = true
    setSentCopy(saved)
    const kept = new Set(sent.fills)
    const unticked = new Set(match.fills.map((f) => f.exec_id).filter((f) => !kept.has(f)))
    guardRef.current = { busy: true, dirty }
    set.mutate(
      { body: sent, saved },
      {
        onSuccess: (answer) => onSaved({ answer, saved, sent, declined: unticked, typed }),
        // A refusal is a clear answer: nothing was stored.
        onError: (error) => {
          if (error instanceof ApiError && error.status < 500) setSentCopy(null)
        },
        onSettled: () => {
          inFlight.current = false
          guardRef.current = { busy: false, dirty }
        },
      },
    )
  }

  const field = (kind: 'fill' | 'exit', label: string, text: string, fills: Match['fills']) => {
    const error = problem?.field === kind ? problem.message : null
    const hint = fills.length > 0 || kind === 'exit'
    return (
      <div className="flex flex-col gap-1">
        <Label htmlFor={`${id}-${kind}`}>{label}</Label>
        <Input
          id={`${id}-${kind}`}
          inputMode="decimal"
          autoComplete="off"
          className="price"
          value={text}
          readOnly={busy}
          onChange={(e) => edit(() => setTyped((t) => ({ ...t, [kind]: e.target.value })))}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-${kind}-error` : `${id}-${kind}-hint`}
        />
        {hint && (
          <p id={`${id}-${kind}-hint`} className="text-xs text-muted-foreground">
            {fills.length > 0 ? (
              <>
                Average of these fills: <span className="price">{price(average(fills))}</span>
              </>
            ) : (
              'No exit price from Bybit yet.'
            )}
          </p>
        )}
        {error && (
          <p id={`${id}-${kind}-error`} role="alert" className="text-xs text-destructive">
            {error}
          </p>
        )}
      </div>
    )
  }

  // Enter in a field does not send past the list of what is lost: it goes to the list first.
  const listed = !unread && !closedByHand && losses.length > 0
  const onEnter = (e: KeyboardEvent<HTMLFormElement>) => {
    if (e.key !== 'Enter' || !listed) return
    if (e.target === lossesRef.current) {
      e.preventDefault()
      if (!e.repeat) formRef.current?.requestSubmit()
    } else if (e.target instanceof HTMLInputElement) {
      e.preventDefault()
      lossesRef.current?.focus()
    }
  }
  const spinner = <Loader2 aria-hidden className="animate-spin" />

  const held = heldFills(match, draft)
  const exitOrders = ordersOf(match, draft.exit)
  const removes = chosen === null && removesMatch(match, draft)
  const groupText = choice !== match.plan_id && ordersOf(match).filter((o) => o.linked).length > 1
  const leftOutText = ordersOf(match).some((o) => !ticked.has(o.id))
  const primary =
    chosen === null
      ? removes
        ? 'Remove the match'
        : 'None of my plans'
      : match.state === 'confirmed'
        ? 'Save the change'
        : 'Confirm'
  const secondary = match.state === 'proposed' || match.state === 'update' ? 'Later' : 'Cancel'

  return (
    <form
      ref={formRef}
      noValidate
      data-busy={pending || undefined}
      onKeyDown={onEnter}
      className="flex flex-col gap-3"
      onSubmit={submit}
    >
      <div className="flex flex-col gap-1 pr-8">
        <DialogTitle ref={titleRef} tabIndex={-1} className="outline-none">
          {formTitle(match)}
        </DialogTitle>
        <DialogDescription>{formDescription(match)}</DialogDescription>
      </div>

      {(stale || (changes && (changes.fills.length > 0 || changes.closed))) && (
        <div role="status" className="flex flex-col items-start gap-1 text-sm text-warning">
          <p>
            {block === 'saved'
              ? 'This was saved.'
              : stale
                ? 'This trade was changed elsewhere meanwhile.'
                : arrived.length > 0
                  ? arrivedText(arrived, symbol, price)
                  : leftBefore.length > 0
                    ? leftOutArrivedText(leftBefore, symbol, price)
                    : 'The position was closed meanwhile.'}
          </p>
          {latest ? (
            <Button
              type="button"
              size="sm"
              variant="outline"
              className={BUSY}
              aria-disabled={reading || undefined}
              aria-busy={reading || undefined}
              onClick={() => {
                if (stale) return void showKnown(typed)
                // The button goes away with what it said.
                titleRef.current?.focus()
                onUpdate(latest)
              }}
            >
              {reading && spinner}
              {stale
                ? 'Show what is known now'
                : changes!.fills.length > 0
                  ? changes!.fills.length === 1
                    ? 'Include it'
                    : 'Include them'
                  : 'Show the exit'}
            </Button>
          ) : null}
        </div>
      )}

      <OrderList
        title="Fills at Bybit"
        orders={ordersOf(match)}
        symbol={symbol}
        decimals={decimals}
        markNew={match.state === 'update'}
        ticked={canLeaveOut(match) ? ticked : undefined}
        busy={busy}
        onToggle={toggle}
      />
      {canLeaveOut(match) && (groupText || leftOutText) && (
        <div className="flex flex-col gap-1 text-xs text-muted-foreground">
          {groupText && <p>These orders are already in the match, so they move together.</p>}
          {leftOutText && (
            <p>
              An order you leave out is not linked. Swellchart may ask about it again, for this plan
              or another.
            </p>
          )}
        </div>
      )}
      {problem?.field === 'orders' && (
        <p role="alert" className="text-sm text-destructive">
          {problem.message}
        </p>
      )}
      {draft.held && held.length > 0 && (
        <OrderList
          title={`Already with plan #${draft.held.plan_id}`}
          orders={ordersOf(
            draft.held,
            held.filter((f) => draft.entry.includes(f)),
          )}
          symbol={symbol}
          decimals={decimals}
        />
      )}
      {exitOrders.length > 0 && (
        <OrderList title="Closed with" orders={exitOrders} symbol={symbol} decimals={decimals} />
      )}
      {chosen !== null && <p className="text-xs text-muted-foreground">{linksText(draft)}</p>}

      <PlanChoice
        own={match.plan_id}
        others={match.other_plans}
        suggested={match.state === 'proposed'}
        decimals={decimals}
        choice={chosen}
        busy={busy}
        onChoose={(next) =>
          edit(() => {
            setChosen(next)
            setHeldCopy(storedFor(match, next, all))
          })
        }
      />
      {problem?.field === 'plan' && (
        <p role="alert" className="text-sm text-destructive">
          {problem.message}
        </p>
      )}
      <p role="status" className="text-sm">
        {chosen !== undefined &&
          !unread &&
          (chosen !== null && closedByHand
            ? closedByHandText(chosen)
            : effectText(match, sending, chosen, picked?.status))}
      </p>

      {chosen !== null && chosen !== undefined && !closedByHand && (
        <>
          {field('fill', 'Entry price', fillText, draft.entry)}
          {showExit && field('exit', 'Exit price', exitText, draft.exit)}
          <div className="flex flex-col gap-1">
            <Label htmlFor={`${id}-notes`}>Notes</Label>
            <Textarea
              id={`${id}-notes`}
              className="wrap-anywhere"
              maxLength={NOTES_MAX}
              value={notes}
              readOnly={busy}
              onChange={(e) =>
                edit(() =>
                  setTyped((t) => ({
                    ...t,
                    notes: { text: e.target.value, plan: match.plan_id, from: choice, theirs },
                  })),
                )
              }
              aria-describedby={`${id}-notes-hint`}
            />
            <p id={`${id}-notes-hint`} className="text-xs text-muted-foreground">
              Optional · {(NOTES_MAX - notes.length).toLocaleString('en-US')} characters left
            </p>
          </div>
          {!showExit && (
            <p className="text-xs text-muted-foreground">
              No exit price from Bybit yet. Swellchart asks again when there is one.
            </p>
          )}
        </>
      )}

      {listed && (
        <div
          ref={lossesRef}
          id={`${id}-losses`}
          tabIndex={-1}
          className="flex flex-col gap-1 rounded-md text-sm text-warning outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          {losses.map((l) => {
            // What this request writes in its place, where it writes there at all.
            const next = l.deleted ? null : form
            const change = (label: string, old: number, value: number | null | undefined) => (
              <li>
                {value != null && !Number.isNaN(value) ? 'Replaces' : 'Removes'} {label}{' '}
                <span className="price">{price(old)}</span>
                {value != null && !Number.isNaN(value) && (
                  <>
                    {' '}
                    with <span className="price">{price(value)}</span>
                  </>
                )}
              </li>
            )
            return (
              <div key={l.plan}>
                <p>
                  Confirming {l.deleted ? 'deletes from' : 'changes'} plan #{l.plan}’s journal:
                </p>
                <ul className="list-disc pl-5">
                  {l.fill !== null && change('entry price', l.fill, next?.fillPrice)}
                  {l.exit !== null && change('exit price', l.exit, next?.exitPrice)}
                  {l.notes !== null && (
                    <li className="wrap-anywhere whitespace-pre-wrap">
                      {next?.notes ? 'Replaces' : 'Removes'} notes “{l.notes}”
                    </li>
                  )}
                </ul>
              </div>
            )
          })}
        </div>
      )}

      <OldAccountNote stale={data?.stale ?? false} />
      {failure && block !== 'saved' && (
        <p role="alert" className="text-sm text-destructive">
          {failure.text}
        </p>
      )}

      <div className="flex flex-wrap justify-end gap-2">
        {failure?.next === 'close' || (failure?.next === 'refresh' && !latest) ? (
          <Button type="button" variant="outline" className="h-10 md:h-8" onClick={onClose}>
            Close
          </Button>
        ) : (
          <>
            <Button
              type="button"
              variant="ghost"
              className={`h-10 md:h-8 ${BUSY}`}
              aria-disabled={pending || undefined}
              onClick={() => (reading || !inFlight.current) && onClose()}
            >
              {secondary}
            </Button>
            {closedByHand || unread ? null : failure?.next === 'refresh' ? (
              <Button
                type="button"
                className={`h-10 md:h-8 ${BUSY}`}
                aria-disabled={reading || undefined}
                aria-busy={reading || undefined}
                onClick={() => void showKnown(typed)}
              >
                {reading && spinner}
                Show what is known now
              </Button>
            ) : (
              <Button
                type="submit"
                variant={removes ? 'destructive' : 'default'}
                className={`h-10 md:h-8 ${BUSY}`}
                aria-disabled={busy || undefined}
                aria-describedby={listed ? `${id}-losses` : undefined}
              >
                {pending && <Loader2 aria-hidden className="animate-spin" />}
                {chosen === undefined ? 'Confirm' : primary}
              </Button>
            )}
          </>
        )}
      </div>
    </form>
  )
}
