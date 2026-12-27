import { X } from 'lucide-react'
import { Popover as PopoverPrimitive } from 'radix-ui'
import { useEffect, useId, useRef, useState } from 'react'

import { useLayout } from '@/app/layout'
import { BottomSheet } from '@/components/BottomSheet'
import { Said } from '@/components/Said'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent } from '@/components/ui/popover'
import type { MarkAt } from '@/features/chart/overlays/ChartMarks'
import { useChart } from '@/features/chart/overlays/hooks'
import { findMark, type MarkCard, type MarkSource } from '@/features/chart/overlays/marks'
import { useHelp } from '@/features/help/helpStore'
import { useTermText } from '@/features/help/loadTermTexts'
import type { TermKey } from '@/features/help/terms'

interface Props {
  at: MarkAt
  /** Tapped or clicked: it stays, and can be used. */
  pinned: boolean
  sources: ReadonlyMap<string, MarkSource>
  onClose: () => void
  /** Esc on a pinned card. */
  onEscape: () => void
}

/** The cards of a mark, and of every mark that shares its label. */
function useCards(id: string, sources: ReadonlyMap<string, MarkSource>): MarkCard[] {
  const { controller } = useChart()
  const members = controller.labels.membersOf(id)
  // What was hit comes first.
  const ids = [id, ...members.filter((m) => m !== id)]
  const cards = new Map<string, MarkCard>()
  for (const member of ids) {
    const found = findMark(sources, member)
    if (found && !found.source.ownCard) {
      const { name, lines, warnings = [] } = found.card
      cards.set([name, ...warnings, ...lines].join('\n'), found.card)
    }
  }
  return [...cards.values()]
}

/** "No stop on this position.": on the short card and first in its details. */
function Warnings({ card }: { card: MarkCard }) {
  return card.warnings?.map((warning, j) => (
    <p key={j} className="text-xs text-warning">
      <Said>{warning}</Said>
    </p>
  ))
}

/** Name, what it is, the value now and the way to Help, for each mark (spec: Words and hints). */
function Body({ card, onClose }: { card: MarkCard; onClose: () => void }) {
  return (
    <>
      {card.term && <Explanation term={card.term} onLeave={onClose} />}
      {card.lines.map((line, i) => (
        <p key={i} className="price text-xs text-muted-foreground">
          <Said>{line}</Said>
        </p>
      ))}
    </>
  )
}

function Explanation({ term, onLeave }: { term: TermKey; onLeave: () => void }) {
  const { text } = useTermText(term, true)
  const opener = useHelp((s) => s.opener)
  return (
    <>
      {text && <p className="text-sm">{text.hint}</p>}
      {opener && (
        <button
          type="button"
          className="order-last self-start rounded-sm text-xs text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
          onClick={() => {
            onLeave()
            opener(term)
          }}
        >
          More in Help →
        </button>
      )}
    </>
  )
}

/** The card of a mark on the chart: 12 px from the pointer, turned away from the edges. */
export default function ChartHint({ at, pinned, sources, onClose, onEscape }: Props) {
  const cards = useCards(at.id, sources)
  const phone = useLayout().mode === 'phone'
  const [details, setDetails] = useState(false)
  const first = cards[0]

  useEffect(() => {
    if (!pinned) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      // The card only: not the selection behind it.
      e.stopPropagation()
      onEscape()
    }
    document.addEventListener('keydown', onKey, true)
    return () => document.removeEventListener('keydown', onKey, true)
  }, [pinned, onEscape])

  // A card chosen in the list takes the keyboard, and is read out with all it says. After a tick:
  // the list gives the focus back as it closes.
  const card = useRef<HTMLDivElement>(null)
  const said = useId()
  useEffect(() => {
    if (!at.listed) return
    const timer = window.setTimeout(() => card.current?.focus())
    return () => window.clearTimeout(timer)
  }, [at.listed])

  if (!first) return null
  const content = cards.map((card, i) => (
    <div key={i} className="flex flex-col gap-1">
      <p className="text-sm font-medium">
        <Said>{card.name}</Said>
      </p>
      <Warnings card={card} />
      {/* On a phone the card is short; "Details" has the rest. */}
      {phone && pinned ? (
        card.lines.slice(0, 2).map((line, j) => (
          <p key={j} className="price text-xs text-muted-foreground">
            <Said>{line}</Said>
          </p>
        ))
      ) : (
        <Body card={card} onClose={onClose} />
      )}
    </div>
  ))

  return (
    <>
      <Popover open={!details}>
        <PopoverPrimitive.Anchor asChild>
          <span aria-hidden className="absolute size-0" style={{ left: at.x, top: at.y }} />
        </PopoverPrimitive.Anchor>
        <PopoverContent
          ref={card}
          data-testid="chart-hint"
          aria-describedby={said}
          aria-label={first.name}
          aria-hidden={pinned ? undefined : true}
          side="top"
          sideOffset={12}
          collisionPadding={8}
          className={`w-[300px] max-w-[calc(100vw-1rem)] gap-2 border p-3 ring-0 data-open:zoom-in-100 data-closed:zoom-out-100 ${pinned ? '' : 'pointer-events-none'}`}
          onOpenAutoFocus={(e) => e.preventDefault()}
          onCloseAutoFocus={(e) => e.preventDefault()}
        >
          <div id={said} className="flex flex-col gap-2">
            {content}
          </div>
          {pinned && (
            <div className="flex items-center justify-end gap-2">
              {phone && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    // A mark with details of its own opens those; else the card opens in full.
                    const found = findMark(sources, at.id)
                    if (!found?.source.opens?.(at.id)) return setDetails(true)
                    onClose()
                    found.source.select?.(at.id)
                  }}
                >
                  Details
                </Button>
              )}
              <Button variant="ghost" size="icon-sm" aria-label="Close" onClick={onClose}>
                <X aria-hidden />
              </Button>
            </div>
          )}
          <PopoverPrimitive.Arrow className="fill-popover drop-shadow-[0_1px_0_var(--muted-foreground)]" />
        </PopoverContent>
      </Popover>
      <BottomSheet
        open={details}
        onOpenChange={(open) => {
          if (open) return
          setDetails(false)
          onClose()
        }}
        title={first.name}
        snapPoints={[0.45, 0.92]}
      >
        <div className="flex flex-col gap-3 px-4 pt-2 pb-4">
          {cards.map((card, i) => (
            <div key={i} className="flex flex-col gap-2">
              {i > 0 && <p className="text-sm font-medium">{card.name}</p>}
              <Warnings card={card} />
              <Body card={card} onClose={onClose} />
            </div>
          ))}
        </div>
      </BottomSheet>
    </>
  )
}
