import { ArrowDownRight, ArrowUpRight, ChevronLeft, X } from 'lucide-react'
import { useEffect, useRef, type CSSProperties, type ReactNode } from 'react'
import { Link } from 'react-router'

import { BottomSheet } from '@/components/BottomSheet'
import { Button } from '@/components/ui/button'
import { useInstruments } from '@/features/instruments/instruments'
import { MoveBody } from '@/features/news/moves/MoveLine'
import { headlineCount, moveWords, NOT_THE_CAUSE } from '@/features/news/moves/text'
import { timeNear } from '@/features/news/text'
import type { PriceMove } from '@/lib/moves'

interface Props {
  /** The moves of the mark, newest first. */
  moves: readonly PriceMove[]
  /** The one of a group that was opened. */
  one: PriceMove | null
  onOpen: (move: PriceMove | null) => void
  asOf: string
  /** What the chart could not do for the move shown. */
  note?: string
  /** Where the card stands beside its mark; null: a sheet, as on a phone. */
  style: CSSProperties | null
  focus: boolean
  onClose: () => void
}

/** The card of a move's mark. A group lists its moves; "Open" goes to one. */
export function MovesCard({ moves, one, onOpen, asOf, note, style, focus, onClose }: Props) {
  const instruments = useInstruments().data ?? []
  const card = useRef<HTMLDivElement>(null)
  const move = one ?? (moves.length === 1 ? moves[0]! : null)
  useEffect(() => {
    if (focus) card.current?.focus()
  }, [focus, move])
  const when = (m: PriceMove) => timeNear(m.ended_at, asOf)
  const several = moves.length === 0 ? 'Sudden moves' : `${moves.length} sudden moves`
  const title = move ? `${moveWords(move)}, ${when(move)}` : several

  const body: ReactNode = (
    <div className="flex flex-col gap-2">
      {one && moves.length > 1 && (
        <Button
          variant="ghost"
          size="sm"
          className="self-start pointer-coarse:h-10"
          onClick={() => onOpen(null)}
        >
          <ChevronLeft aria-hidden />
          All {moves.length} moves
        </Button>
      )}
      {note && <p className="text-xs">{note}</p>}
      {moves.length === 0 ? (
        <p>No sudden move in view. Scroll the chart to find one.</p>
      ) : move ? (
        <MoveBody
          key={move.id}
          move={move}
          instrument={instruments.find((i) => i.key === move.instrument)}
          onChart
        />
      ) : (
        <>
          <ul className="divide-y">
            {moves.map((m) => {
              const Icon = m.direction === 'up' ? ArrowUpRight : ArrowDownRight
              return (
                <li key={m.id} className="flex items-center gap-2 py-1.5">
                  <time dateTime={m.ended_at} className="price text-xs text-muted-foreground">
                    {when(m)}
                  </time>
                  <Icon aria-hidden className="size-4 shrink-0" />
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="text-sm">{moveWords(m)}</span>
                    <span className="text-xs text-muted-foreground">{headlineCount(m)}</span>
                  </span>
                  <Button
                    variant="outline"
                    size="sm"
                    className="pointer-coarse:h-10"
                    aria-label={`Open: ${moveWords(m)}, ${when(m)}`}
                    onClick={() => onOpen(m)}
                  >
                    Open
                  </Button>
                </li>
              )
            })}
          </ul>
          <p className="text-xs text-muted-foreground">{NOT_THE_CAUSE}</p>
        </>
      )}
      <Link
        to="/news?tab=moves"
        className="inline-flex items-center self-start rounded-sm text-xs underline underline-offset-2 outline-none focus-visible:ring-3 focus-visible:ring-ring/50 pointer-coarse:min-h-10"
      >
        All sudden moves
      </Link>
    </div>
  )

  if (!style) {
    return (
      <BottomSheet open onOpenChange={(open) => !open && onClose()} title={title}>
        <div className="px-4 pt-2 pb-4">{body}</div>
      </BottomSheet>
    )
  }
  return (
    <div
      ref={card}
      role="dialog"
      aria-label={title}
      data-testid="moves-card"
      tabIndex={-1}
      style={style}
      className="absolute z-30 flex flex-col gap-2 overflow-y-auto rounded-md border bg-popover p-3 text-sm text-popover-foreground shadow-md outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <div className="flex items-start justify-between gap-2">
        <p className="font-medium">{title}</p>
        <Button variant="ghost" size="icon-xs" aria-label="Close" onClick={onClose}>
          <X aria-hidden />
        </Button>
      </div>
      {body}
    </div>
  )
}
