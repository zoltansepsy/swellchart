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
  latestOf,
  matchBody,
  orderProblem,
  ordersOf,
  removesMatch,
  savedMatch,
  shownPrice,
  tickedOrders,
  toggleOrder,
  type Choice,
} from './draft'
import {
  arrivedText,
  effectText,
  failureOf,
  formDescription,
  formTitle,
  heldFills,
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
  /** Another copy, with nothing typed or chosen. */
  onRestart: (match: Match) => void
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
}: Props) {
  const id = useId()
  const client = useQueryClient()
  const instruments = useInstruments().data
  const { data } = useMatches({ watch: true })
  const all = data?.matches ?? []
  const set = useSetMatch()

  const [chosen, setChosen] = useState<Choice | undefined>(match.plan_id ?? undefined)
  const [leftOut, setLeftOut] = useState<ReadonlySet<string>>(new Set<string>())
  const [typed, setTyped] = useState<{ fill?: string; exit?: string; notes?: string }>({})
  const [problem, setProblem] = useState<{
    field: 'orders' | 'fill' | 'exit' | 'plan'
    message: string
  } | null>(null)
  // `isPending` arrives a render late, so a double click would send twice: this is set at once.
  const inFlight = useRef(false)

  const choice: Choice = chosen ?? null
  const draft = draftFor(match, choice, leftOut, all)
  const ticked = tickedOrders(match, choice, leftOut)
  const picked = usePlan(choice === null ? null : String(choice)).plan
  const decimals = decimalsOf(match.instrument, instruments)
  const symbol = symbolOfMatch(match)
  const price = (value: number) => formatExactPrice(shownPrice(value, decimals), decimals)

  const fillText = typed.fill ?? fieldText(shownPrice(draft.fillPrice, decimals))
  const exitText =
    typed.exit ?? (draft.exitPrice === null ? '' : fieldText(shownPrice(draft.exitPrice, decimals)))
  const notes = typed.notes ?? (draft.held ?? match).notes ?? ''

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
    if (next) onRestart(next)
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
      const fill = readPrice('fill', fillText)
      if (fill === null) return
      fillPrice = fill
      if (draft.exitPrice !== null) {
        exitPrice = readPrice('exit', exitText)
        if (exitPrice === null) return
      }
    }
    setProblem(null)
    const form = { fillPrice, exitPrice, notes }
    const sent = matchBody(draft, chosen, form)
    const saved = savedMatch(match, draft, chosen, form)
    inFlight.current = true
    guardRef.current = { busy: true, dirty }
    set.mutate(
      { body: sent, saved },
      {
        onSuccess: (answer) => onSaved({ answer, saved, sent }),
        onSettled: () => {
          inFlight.current = false
          guardRef.current = { busy: false, dirty }
        },
      },
    )
  }

  const stored = picked?.journal.find((j) => j.from_fills)
  const field = (
    kind: 'fill' | 'exit',
    label: string,
    text: string,
    fills: Match['fills'],
    journal: number | null | undefined,
  ) => (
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
        aria-invalid={problem?.field === kind ? true : undefined}
        aria-describedby={`${id}-${kind}-hint`}
      />
      <div id={`${id}-${kind}-hint`} className="text-xs text-muted-foreground">
        {fills.length > 0 && (
          <p>
            Average of these fills: <span className="price">{price(average(fills))}</span>
          </p>
        )}
        {match.state === 'update' && choice === match.plan_id && journal != null && (
          <p>
            Your journal says <span className="price">{price(journal)}</span>
          </p>
        )}
      </div>
      {problem?.field === kind && (
        <p role="alert" className="text-xs text-destructive">
          {problem.message}
        </p>
      )}
    </div>
  )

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

      {changes && (changes.fills.length > 0 || changes.closed || changes.gone) && (
        <div role="status" className="flex flex-col items-start gap-1 text-sm text-warning">
          <p>
            {changes.gone
              ? 'This trade was changed elsewhere meanwhile.'
              : changes.fills.length > 0
                ? arrivedText(changes.fills, symbol, price)
                : 'The position was closed meanwhile.'}
          </p>
          {latest ? (
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => (changes.gone ? onRestart(latest) : onUpdate(latest))}
            >
              {changes.gone
                ? 'Show what is known now'
                : changes.fills.length > 0
                  ? changes.fills.length === 1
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
        onChoose={(next) => edit(() => setChosen(next))}
      />
      {problem?.field === 'plan' && (
        <p role="alert" className="text-sm text-destructive">
          {problem.message}
        </p>
      )}
      <p role="status" className="text-sm">
        {chosen !== undefined && effectText(match, draft, chosen, picked?.status)}
      </p>

      {chosen !== null && chosen !== undefined && (
        <>
          {field('fill', 'Entry price', fillText, draft.entry, stored?.fill_price)}
          {draft.exitPrice !== null &&
            field('exit', 'Exit price', exitText, draft.exit, stored?.exit_price)}
          <div className="flex flex-col gap-1">
            <Label htmlFor={`${id}-notes`}>Notes</Label>
            <Textarea
              id={`${id}-notes`}
              maxLength={NOTES_MAX}
              value={notes}
              readOnly={pending}
              onChange={(e) => edit(() => setTyped((t) => ({ ...t, notes: e.target.value })))}
              aria-describedby={`${id}-notes-hint`}
            />
            <p id={`${id}-notes-hint`} className="text-xs text-muted-foreground">
              Optional · {(NOTES_MAX - notes.length).toLocaleString('en-US')} characters left
            </p>
          </div>
          {draft.exitPrice === null && (
            <p className="text-xs text-muted-foreground">
              Still open at Bybit. Swellchart asks again when it is closed.
            </p>
          )}
        </>
      )}

      <OldAccountNote stale={data?.stale ?? false} />
      {failure && (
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
            {failure?.next === 'refresh' ? (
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
