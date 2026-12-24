import { useEffect, useRef, useState, type RefObject } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { useInstruments } from '@/features/instruments/instruments'
import { needsAnswer, useMatches } from '@/features/matches/queries'
import { symbolOfMatch } from '@/features/matches/text'
import { decimalsOf, formatExactPrice } from '@/features/plans/format'
import type { Match } from '@/lib/matches'
import { useMatchReview } from '@/stores/matchReview'
import { totalQty } from './draft'
import { MatchForm, type Guard, type Saved, type Typed } from './MatchForm'
import { resultText } from './messages'

interface Props {
  open: boolean
  match: Match
  /** Counts the openings: each one starts anew. */
  opening: number
  onClose: () => void
  onCloseAutoFocus: (event: Event) => void
}

/** Confirms, changes or takes back the match between Bybit fills and a trade plan. */
export default function MatchDialog({ open, match, opening, onClose, onCloseAutoFocus }: Props) {
  const guardRef = useRef<Guard>({ busy: false, dirty: false })
  const titleRef = useRef<HTMLHeadingElement>(null)
  const close = () => {
    if (!guardRef.current.busy) onClose()
  }
  return (
    <Dialog open={open} onOpenChange={(next) => !next && close()}>
      <DialogContent
        className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg"
        // Here, not in an effect: over a sheet, its focus trap is still on before this.
        onOpenAutoFocus={(e) => {
          e.preventDefault()
          titleRef.current?.focus()
        }}
        onCloseAutoFocus={onCloseAutoFocus}
        onEscapeKeyDown={(e) => {
          if (guardRef.current.busy) e.preventDefault()
        }}
        onInteractOutside={(e) => {
          if (guardRef.current.busy || guardRef.current.dirty) e.preventDefault()
        }}
      >
        <Review
          key={opening}
          match={match}
          guardRef={guardRef}
          titleRef={titleRef}
          onClose={close}
        />
      </DialogContent>
    </Dialog>
  )
}

function Review({
  match,
  guardRef,
  titleRef,
  onClose,
}: {
  match: Match
  guardRef: RefObject<Guard>
  titleRef: RefObject<HTMLHeadingElement | null>
  onClose: () => void
}) {
  // The copy the member works on. It changes only when they ask for it.
  const [form, setForm] = useState<{
    match: Match
    version: number
    typed: Typed
    declined: ReadonlySet<string>
  }>({ match, version: 0, typed: {}, declined: new Set() })
  const [result, setResult] = useState<Saved | null>(null)

  if (!result) {
    return (
      <MatchForm
        key={form.version}
        match={form.match}
        guardRef={guardRef}
        titleRef={titleRef}
        initialTyped={form.typed}
        declined={form.declined}
        onUpdate={(next) => setForm((f) => ({ ...f, match: next }))}
        onRestart={(next, typed) =>
          setForm((f) => ({ ...f, match: next, version: f.version + 1, typed }))
        }
        onSaved={setResult}
        onClose={onClose}
      />
    )
  }
  return (
    <Result
      result={result}
      titleRef={titleRef}
      guardRef={guardRef}
      onChange={() => {
        setForm((f) => ({
          match: result.saved,
          version: f.version + 1,
          // "None of my plans" sent nothing of what was typed.
          typed: result.sent.plan_id === null ? result.typed : {},
          declined: result.declined,
        }))
        setResult(null)
      }}
      onClose={onClose}
    />
  )
}

function Result({
  result: { answer, saved, sent },
  titleRef,
  guardRef,
  onChange,
  onClose,
}: {
  result: Saved
  titleRef: RefObject<HTMLHeadingElement | null>
  guardRef: RefObject<Guard>
  onChange: () => void
  onClose: () => void
}) {
  const instruments = useInstruments().data
  const { data } = useMatches({ watch: true })
  const decimals = decimalsOf(saved.instrument, instruments)
  const fills = new Set(saved.fills.map((f) => f.exec_id))
  const others = (data?.matches ?? []).filter(
    (m) =>
      needsAnswer(m) && m.plan_id !== saved.plan_id && !m.fills.some((f) => fills.has(f.exec_id)),
  )
  useEffect(() => {
    guardRef.current = { busy: false, dirty: false }
    titleRef.current?.focus()
  }, [guardRef, titleRef])
  const text = resultText(
    answer,
    {
      qty: totalQty(saved.fills),
      fillPrice: sent.plan_id === null ? saved.fill_price : sent.fill_price,
      exitPrice: sent.plan_id === null ? null : sent.exit_price,
      symbol: symbolOfMatch(saved),
    },
    (value) => formatExactPrice(value, decimals),
  )
  return (
    <div className="flex flex-col gap-3">
      <DialogTitle ref={titleRef} tabIndex={-1} className="pr-8 outline-none">
        Saved
      </DialogTitle>
      <DialogDescription className="tabular-nums">{text}</DialogDescription>
      <div className="flex flex-wrap justify-end gap-2">
        <Button type="button" variant="ghost" className="h-10 md:h-8" onClick={onChange}>
          Change this
        </Button>
        <Button
          type="button"
          variant={others.length > 0 ? 'outline' : 'default'}
          className="h-10 md:h-8"
          onClick={onClose}
        >
          Close
        </Button>
        {others.length > 0 && (
          <Button
            type="button"
            className="h-10 md:h-8"
            onClick={() => useMatchReview.getState().open(others[0]!)}
          >
            Next trade ({others.length} left)
          </Button>
        )}
      </div>
    </div>
  )
}
