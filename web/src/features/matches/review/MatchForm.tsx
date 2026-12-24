import { useQueryClient } from '@tanstack/react-query'
import { Loader2 } from 'lucide-react'
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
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
import type { Match, MatchChanged, MatchIn, Matches } from '@/lib/matches'
import {
  average,
  canLeaveOut,
  changesSince,
  draftFor,
  fieldText,
  heldBy,
  isStored,
  latestOf,
  matchBody,
  notesFor,
  orderProblem,
  ordersOf,
  removesMatch,
  savedMatch,
  shownPrice,
  tickedOrders,
  toggleOrder,
  wasSaved,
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

  const choice: Choice = chosen ?? null
  const draft = draftFor(match, choice, leftOut, heldCopy ? [heldCopy] : [])
  const ticked = tickedOrders(match, choice, leftOut)
  const picked = usePlan(choice === null ? null : String(choice)).plan
  const decimals = decimalsOf(match.instrument, instruments)
  const symbol = symbolOfMatch(match)
  const price = (value: number) => formatExactPrice(shownPrice(value, decimals), decimals)
  const asField = (value: number) => fieldText(shownPrice(value, decimals))

  // What the chosen plan's journal holds from fills. It may have been edited.
  const stored = picked?.journal.find((j) => j.from_fills)
  // An entry whose fills are gone (the account was connected again) is kept as it is written.
  const lost = !!stored && !draft.held && !(isStored(match) && choice === match.plan_id)
  const fillDefault = (lost ? stored.fill_price : null) ?? draft.fillPrice
  const storedExit = stored?.exit_price ?? null
  const exitDefault = lost ? (storedExit ?? draft.exitPrice) : (draft.exitPrice ?? storedExit)

  const fillText = typed.fill ?? asField(fillDefault)
  const exitText = typed.exit ?? (exitDefault === null ? '' : asField(exitDefault))
  // With no exit at Bybit, the field may be emptied: the journal then loses its price.
  const exitDropped = draft.exit.length === 0 && storedExit !== null && exitText.trim() === ''
  const showExit = draft.exit.length > 0 || exitDefault !== null
  const sending = { ...draft, fillPrice: fillDefault, exitPrice: exitDropped ? null : exitDefault }
  const theirs =
    (choice === match.plan_id
      ? match.notes
      : (stored?.notes ?? heldBy(match, choice, all)?.notes)) ?? ''
  const { text: notes, replaced } = notesFor(match, choice, theirs, typed.notes)
  const closedByHand =
    picked?.journal.some((j) => j.taken && !j.from_fills && j.exit_price !== null) ?? false

  const pending = set.isPending
  const dirty =
    chosen !== (match.plan_id ?? undefined) || leftOut.size > 0 || Object.keys(typed).length > 0
  useLayoutEffect(() => {
    guardRef.current = { busy: pending, dirty }
  }, [guardRef, pending, dirty])
  // Not a layout effect: the opener has to be remembered before the focus moves in.
  useEffect(() => titleRef.current?.focus(), [titleRef])

  const failure = set.error ? failureOf(set.error) : null
  const latest = latestOf(match, all)
  const changes = !pending && data && failure?.next !== 'refresh' ? changesSince(match, all) : null
  // The answer got lost, but the list shows it arrived.
  const arrivedSaved = !!set.error && sentCopy !== null && wasSaved(match, sentCopy, all)
  const stale = arrivedSaved || !!changes?.edited || !!changes?.gone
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

  const showKnown = async () => {
    await client.refetchQueries({ queryKey: matchKeys.list })
    const list = client.getQueryData<Matches>(matchKeys.list)?.matches ?? []
    const next = latestOf(match, list)
    if (next) onRestart(next, typed)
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
    // Sending would overwrite what was stored meanwhile: it is read first.
    if (arrivedSaved || changes?.edited) return
    if (chosen === undefined) {
      setProblem({ field: 'plan', message: 'Choose a plan.' })
      return
    }
    const orders = orderProblem(match, chosen, ticked)
    if (orders) {
      setProblem({ field: 'orders', message: orders })
      return
    }
    let fillPrice = draft.fillPrice
    let exitPrice = draft.exitPrice
    if (chosen !== null) {
      if (closedByHand) return
      // Without the plan it is not known what confirming would replace.
      if (!picked) {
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
    const form = { fillPrice, exitPrice, notes }
    const sent = matchBody(draft, chosen, form)
    const saved = savedMatch(match, draft, chosen, form)
    inFlight.current = true
    setSentCopy(saved)
    const kept = new Set(sent.fills)
    const unticked = new Set(match.fills.map((f) => f.exec_id).filter((f) => !kept.has(f)))
    guardRef.current = { busy: true, dirty }
    set.mutate(
      { body: sent, saved },
      {
        onSuccess: (answer) => onSaved({ answer, saved, sent, declined: unticked }),
        onSettled: () => {
          inFlight.current = false
          guardRef.current = { busy: false, dirty }
        },
      },
    )
  }

  const field = (
    kind: 'fill' | 'exit',
    label: string,
    text: string,
    fills: Match['fills'],
    journal: number | null | undefined,
  ) => {
    const same = journal != null && (parsePrice(text) === journal || text === asField(journal))
    const agrees =
      same && (fills.length === 0 || asField(average(fills)) === asField(journal as number))
    const error = problem?.field === kind ? problem.message : null
    return (
      <div className="flex flex-col gap-1">
        <Label htmlFor={`${id}-${kind}`}>{label}</Label>
        <Input
          id={`${id}-${kind}`}
          inputMode="decimal"
          autoComplete="off"
          className="price"
          value={text}
          readOnly={pending}
          onChange={(e) => edit(() => setTyped((t) => ({ ...t, [kind]: e.target.value })))}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-${kind}-error` : `${id}-${kind}-hint`}
        />
        <div id={`${id}-${kind}-hint`} className="text-xs text-muted-foreground">
          {fills.length > 0 && (
            <p>
              Average of these fills: <span className="price">{price(average(fills))}</span>
            </p>
          )}
          {kind === 'exit' && fills.length === 0 && <p>No exit price from Bybit yet.</p>}
          {journal != null && !agrees && !(kind === 'exit' && exitDropped) && (
            <p>
              Your journal says <span className="price">{price(journal)}</span>
              {!same && '. Confirming replaces it.'}
            </p>
          )}
          {kind === 'exit' && exitDropped && (
            <p className="text-warning">
              Confirming removes the exit price <span className="price">{price(storedExit!)}</span>{' '}
              from your journal.
            </p>
          )}
        </div>
        {error && (
          <p id={`${id}-${kind}-error`} role="alert" className="text-xs text-destructive">
            {error}
          </p>
        )}
      </div>
    )
  }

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
      noValidate
      data-busy={pending || undefined}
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
            {arrivedSaved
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
              onClick={() => {
                if (stale) return onRestart(latest, typed)
                // The button goes away with what it said.
                titleRef.current?.focus()
                onUpdate(latest)
              }}
            >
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
        busy={pending}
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
        busy={pending}
        onChoose={(next) =>
          edit(() => {
            setChosen(next)
            setHeldCopy(heldBy(match, next, all))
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
          (chosen !== null && closedByHand
            ? closedByHandText(chosen)
            : effectText(match, sending, chosen, picked?.status))}
      </p>

      {chosen !== null && chosen !== undefined && !closedByHand && (
        <>
          {field('fill', 'Entry price', fillText, draft.entry, stored?.fill_price)}
          {showExit && field('exit', 'Exit price', exitText, draft.exit, storedExit)}
          <div className="flex flex-col gap-1">
            <Label htmlFor={`${id}-notes`}>Notes</Label>
            <Textarea
              id={`${id}-notes`}
              maxLength={NOTES_MAX}
              value={notes}
              readOnly={pending}
              onChange={(e) =>
                edit(() =>
                  setTyped((t) => ({
                    ...t,
                    notes: { text: e.target.value, from: choice, theirs },
                  })),
                )
              }
              aria-describedby={`${id}-notes-hint`}
            />
            <p id={`${id}-notes-hint`} className="text-xs text-muted-foreground">
              Optional · {(NOTES_MAX - notes.length).toLocaleString('en-US')} characters left
            </p>
            {replaced && (
              <div className="text-xs text-warning">
                <p>Confirming replaces these notes of plan #{chosen}:</p>
                <blockquote className="whitespace-pre-wrap break-words border-l-2 pl-2">
                  {replaced}
                </blockquote>
              </div>
            )}
          </div>
          {!showExit && (
            <p className="text-xs text-muted-foreground">
              No exit price from Bybit yet. Swellchart asks again when there is one.
            </p>
          )}
        </>
      )}

      <OldAccountNote stale={data?.stale ?? false} />
      {failure && !arrivedSaved && (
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
              onClick={() => !inFlight.current && onClose()}
            >
              {secondary}
            </Button>
            {chosen !== null && closedByHand ? null : arrivedSaved ||
              changes?.edited ? null : failure?.next === 'refresh' ? (
              <Button type="button" className="h-10 md:h-8" onClick={() => void showKnown()}>
                Show what is known now
              </Button>
            ) : (
              <Button
                type="submit"
                variant={removes ? 'destructive' : 'default'}
                className={`h-10 md:h-8 ${BUSY}`}
                aria-disabled={pending || undefined}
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
