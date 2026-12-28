import { Activity } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { EmptyState } from '@/components/EmptyState'
import { Hint } from '@/components/Hint'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { useInstruments } from '@/features/instruments/instruments'
import { FastNews } from '@/features/news/FastNews'
import { useMove, type useMoves } from '@/features/news/moves/api'
import { movesByDay } from '@/features/news/moves/days'
import { MoveLine } from '@/features/news/moves/MoveLine'
import { moveWords } from '@/features/news/moves/text'
import { dayHeading } from '@/features/news/text'
import { formatClock } from '@/lib/format'
import type { PriceMove } from '@/lib/moves'
import type { NewsPage } from '@/lib/news'

const GONE = 'This move is no longer here.'

interface MovesListProps {
  query: ReturnType<typeof useMoves>
  /** How the fast source is doing, from the headlines' query; absent until that has answered. */
  fast?: { page: NewsPage; stale: boolean }
  /** The move a link named: null for none, NaN for one that names nothing. */
  linked: number | null
}

export function MovesList({ query, fast, linked }: MovesListProps) {
  const instruments = useInstruments().data ?? []
  /** What the member opened or closed; the linked move is open until closed. */
  const [choices, setChoices] = useState<Record<number, boolean>>({})
  // A link opens its move again, also one that was closed before.
  const [named, setNamed] = useState(linked)
  if (!Object.is(named, linked)) {
    setNamed(linked)
    if (linked !== null) setChoices(({ [linked]: _closed, ...others }) => others)
  }
  const list = useRef<HTMLDivElement>(null)
  const [announcement, setAnnouncement] = useState('')
  const [focusId, setFocusId] = useState<number | null>(null)
  useEffect(() => {
    if (focusId === null) return
    const entry = list.current?.querySelector<HTMLElement>(`[data-move="${focusId}"]`)
    if (!entry) return // not drawn yet
    if (document.activeElement === document.body) entry.focus()
    setFocusId(null)
  }, [focusId, query.data])

  const loaded = query.data?.pages.flatMap((p) => p.moves)
  const valid = linked !== null && Number.isSafeInteger(linked) && linked > 0
  const inList = valid && (loaded?.some((m) => m.id === linked) ?? false)
  // One that is older than what is loaded, or gone.
  const other = useMove(valid ? linked : 0, valid && loaded !== undefined && !inList)

  async function loadOlder() {
    if (query.isFetchingNextPage) return
    const before = new Set(loaded?.map((m) => m.id))
    setAnnouncement('')
    const result = await query.fetchNextPage()
    if (result.isError || !result.data) return
    const added = result.data.pages.flatMap((p) => p.moves).filter((m) => !before.has(m.id))
    setAnnouncement(`${added.length} older ${added.length === 1 ? 'move' : 'moves'} loaded.`)
    if (!result.hasNextPage) setFocusId(added[0]?.id ?? null)
  }

  const line = (m: PriceMove) => (
    <MoveLine
      key={m.id}
      move={m}
      instrument={instruments.find((i) => i.key === m.instrument)}
      open={choices[m.id] ?? m.id === linked}
      onToggle={() =>
        setChoices((before) => ({ ...before, [m.id]: !(before[m.id] ?? m.id === linked) }))
      }
      reveal={m.id === linked}
    />
  )

  return (
    <div className="flex flex-col gap-3">
      <p className="relative text-xs text-muted-foreground">
        Bitcoin moving far more than usual for the hour <Hint term="sudden-move" bare />. Times are
        this device's local time. Telegram messages use the time zone of your alert settings.
      </p>
      {fast && (
        <FastNews fast={fast.page.fast_news} now={new Date(fast.page.as_of)} stale={fast.stale} />
      )}
      <QueryStates
        query={query}
        label="sudden moves"
        skeleton={<ListSkeleton label="sudden moves" />}
        isEmpty={() => false}
      >
        {(data) => {
          const first = data.pages[0]!
          // The server's clock, as of the newest answer.
          const now = new Date(first.as_of)
          const moves = data.pages.flatMap((p) => p.moves)
          const days = movesByDay(moves, now)
          const last = moves[0]
          // Offline a query pauses instead of failing.
          const stale = query.isRefetchError || query.isPaused
          return (
            <div ref={list} className="flex flex-col gap-3">
              {stale && (
                <p role="status" className="text-xs text-muted-foreground">
                  Could not refresh. Shown as read at {formatClock(first.as_of, new Date())}.
                </p>
              )}
              {linked !== null && !inList && (!valid || other.data === null) && (
                <p role="status" className="rounded-lg border p-3 text-sm">
                  {GONE}
                </p>
              )}
              {valid && !inList && other.isError && (
                <p role="status" className="rounded-lg border p-3 text-sm">
                  Could not load the move of the link.
                </p>
              )}
              {!inList && other.data && (
                <section aria-label="The move of the link">
                  <h2 className="text-sm font-medium text-muted-foreground">
                    The move of the link · {dayHeading(other.data.ended_at, now)}
                  </h2>
                  <ul className="divide-y">{line(other.data)}</ul>
                </section>
              )}
              {days[0]?.day !== 'Today' && (
                <div className="rounded-lg border">
                  <EmptyState icon={Activity} compact title="No sudden move found today">
                    {last
                      ? `The last one: ${dayHeading(last.ended_at, now)} ${formatClock(
                          last.ended_at,
                          new Date(last.ended_at),
                        )}, ${moveWords(last).toLowerCase()}.`
                      : 'None is recorded yet.'}
                  </EmptyState>
                </div>
              )}
              {days.map(({ day, moves }, i) => {
                // The oldest day loaded may go on: no count that is not whole.
                const whole = i < days.length - 1 || !query.hasNextPage
                return (
                  <section key={day} aria-label={day}>
                    <h2 className="text-sm font-medium text-muted-foreground">
                      {day}
                      {whole && ` · ${moves.length} ${moves.length === 1 ? 'move' : 'moves'}`}
                    </h2>
                    <ul className="divide-y">{moves.map(line)}</ul>
                  </section>
                )
              })}
              <p role="status" className="sr-only">
                {announcement}
              </p>
              {query.hasNextPage && (
                <Button
                  variant="outline"
                  size="sm"
                  className="self-center pointer-coarse:h-10"
                  onClick={() => void loadOlder()}
                >
                  {query.isFetchingNextPage ? 'Loading…' : 'Show more'}
                </Button>
              )}
              {query.isFetchNextPageError && (
                <p role="status" className="text-center text-xs text-muted-foreground">
                  Could not load older moves.
                </p>
              )}
            </div>
          )
        }}
      </QueryStates>
    </div>
  )
}
