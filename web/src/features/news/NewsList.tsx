import { ChevronRight, Loader2, Newspaper } from 'lucide-react'
import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import type { useNews } from '@/features/news/api'
import { FastNews } from '@/features/news/FastNews'
import { folded, foldWords } from '@/features/news/fold'
import { HeadlineItem } from '@/features/news/HeadlineItem'
import { SourceNotes } from '@/features/news/SourceNotes'
import { dayHeading, filtersOn, noFastNews } from '@/features/news/text'
import { ApiError } from '@/lib/api'
import { formatClock } from '@/lib/format'
import type { Headline, NewsFilter } from '@/lib/news'
import { cn } from '@/lib/utils'

/** The entries, which arrive newest first, under the day each is listed at. */
function byDay(headlines: Headline[], now: Date) {
  const days: { day: string; headlines: Headline[] }[] = []
  for (const h of headlines) {
    const day = dayHeading(h.listed_at, now)
    const last = days.at(-1)
    if (last?.day === day) last.headlines.push(h)
    else days.push({ day, headlines: [h] })
  }
  return days
}

/** One day's entries, of which runs of posts are folded. */
function Day({
  headlines,
  fold,
  goesOn,
  opened,
  setOpened,
  openId,
}: {
  headlines: Headline[]
  fold: boolean
  goesOn: boolean
  /** The posts the reader has in sight: a fold that holds one is open, whatever joins it. */
  opened: ReadonlySet<number>
  setOpened: (change: (before: Set<number>) => Set<number>) => void
  openId?: number
}) {
  const keep = (id: number) => setOpened((before) => new Set(before).add(id))
  const row = (h: Headline) => (
    <HeadlineItem key={h.id} headline={h} defaultOpen={h.id === openId} onOpen={keep} />
  )
  const entries = fold
    ? folded(headlines, { goesOn })
    : headlines.map((headline) => ({ type: 'row' as const, headline }))
  return (
    <ul className="divide-y">
      {entries.flatMap((entry) => {
        if (entry.type === 'row') return [row(entry.headline)]
        const { posts, more } = entry
        const open = posts.some((p) => opened.has(p.id))
        const toggle = () =>
          setOpened((before) => {
            const after = new Set(before)
            for (const p of posts) {
              if (open) after.delete(p.id)
              else after.add(p.id)
            }
            return after
          })
        return [
          // Keyed by its oldest post: new ones join at the other end, and the focus stays.
          <li key={`fold-${posts.at(-1)!.id}`} className="py-1">
            <Button
              variant="ghost"
              size="sm"
              data-holds={posts.map((p) => p.id).join(' ')}
              className="h-auto min-h-7 w-full justify-start py-1 text-left font-normal wrap-anywhere whitespace-normal text-muted-foreground pointer-coarse:min-h-10"
              aria-expanded={open}
              onClick={toggle}
            >
              <ChevronRight aria-hidden className={cn(open && 'rotate-90')} />
              <span>{foldWords(posts, more)}</span>
            </Button>
          </li>,
          ...(open ? posts.map(row) : []),
        ]
      })}
    </ul>
  )
}

interface NewsListProps {
  query: ReturnType<typeof useNews>
  filter: NewsFilter
  onShowAll: () => void
  /** The screen loads older pages; the drawer shows the newest only. */
  older?: boolean
  /** The entry shown expanded, for stories. */
  openId?: number
  compact?: boolean
  /** The rows kept in sight, held by a parent that outlives the list (a tab is left and back). */
  kept?: [Set<number>, Dispatch<SetStateAction<Set<number>>>]
}

export function NewsList(props: NewsListProps) {
  const { query, filter, onShowAll, older, openId, compact, kept } = props
  const filtered = filtersOn(filter)
  const own = useState<Set<number>>(new Set())
  const [opened, setOpened] = kept ?? own
  const list = useRef<HTMLDivElement>(null)
  /** What the last "Load older" brought, for those who do not see it arrive. */
  const [announcement, setAnnouncement] = useState('')
  /** The entry that takes the focus when the button goes away from under it. */
  const [focusId, setFocusId] = useState<number | null>(null)
  useEffect(() => {
    if (focusId === null) return
    const entry = list.current?.querySelector<HTMLElement>(
      `[data-headline="${focusId}"], [data-holds~="${focusId}"]`,
    )
    if (!entry) return // not drawn yet
    // Not if the member has moved on meanwhile.
    if (document.activeElement === document.body) entry.focus()
    setFocusId(null)
  }, [focusId, query.data])

  // An API without the endpoint yet (or rolled back).
  if (!query.data && query.error instanceof ApiError && query.error.status === 404) {
    return (
      <ErrorState
        title="News is not available yet"
        compact={compact}
        retrying={query.isFetching}
        onRetry={() => void query.refetch()}
      />
    )
  }

  async function loadOlder() {
    // Not `disabled`, which would drop the focus: a press while loading does nothing.
    if (query.isFetchingNextPage) return
    const before = new Set(query.data?.pages.flatMap((p) => p.headlines.map((h) => h.id)))
    setAnnouncement('')
    const result = await query.fetchNextPage()
    if (result.isError || !result.data) return
    const added = result.data.pages.flatMap((p) => p.headlines).filter((h) => !before.has(h.id))
    setAnnouncement(
      `${added.length} older ${added.length === 1 ? 'headline' : 'headlines'} loaded.`,
    )
    if (!result.hasNextPage) setFocusId(added[0]?.id ?? null)
  }

  return (
    <QueryStates
      query={query}
      label="news"
      compact={compact}
      skeleton={<ListSkeleton label="news" />}
      isEmpty={() => false}
    >
      {(data) => {
        const first = data.pages[0]!
        // The server's clock, as of the newest answer.
        const now = new Date(first.as_of)
        const days = byDay(
          data.pages.flatMap((p) => p.headlines),
          now,
        )
        // An older server says nothing of this, and has no posts.
        const goesOn = data.pages.at(-1)!.continues_with_post === true
        // Offline a query pauses instead of failing: what it has is just as old.
        const stale = query.isRefetchError || query.isPaused
        const quiet = filter.source === 'tree' ? noFastNews(first.fast_news) : null
        return (
          <div ref={list} className="flex flex-col gap-2">
            {stale && (
              <p role="status" className="text-xs text-muted-foreground">
                Could not refresh. Shown as read at {formatClock(first.as_of, new Date())}.
              </p>
            )}
            {/* Nothing of the fast source is in a list of one feed. */}
            {(filter.source === null || filter.source === 'tree') && (
              <FastNews fast={first.fast_news} now={now} stale={stale} />
            )}
            <SourceNotes sources={first.sources} now={now} />
            {days.length === 0 && (
              <EmptyState
                icon={Newspaper}
                compact={compact}
                title={
                  filtered.length > 0 ? 'No headlines match these filters' : 'No headlines yet'
                }
                action={
                  filtered.length > 0 ? (
                    <Button
                      variant="outline"
                      size="sm"
                      className="pointer-coarse:h-10"
                      onClick={onShowAll}
                    >
                      Show all
                    </Button>
                  ) : undefined
                }
              >
                {quiet && `${quiet} `}
                {filtered.length > 0
                  ? `On: ${filtered.join(', ')}.`
                  : 'They appear here as the sources are read.'}
              </EmptyState>
            )}
            {days.map(({ day, headlines }, i) => (
              <section key={day} aria-label={day}>
                <h2 className="text-sm font-medium text-muted-foreground">{day}</h2>
                <Day
                  headlines={headlines}
                  // "Posts only" asks for every post.
                  fold={filter.posts !== 'only'}
                  goesOn={goesOn && i === days.length - 1}
                  opened={opened}
                  setOpened={setOpened}
                  openId={openId}
                />
              </section>
            ))}
            {older && query.hasNextPage && (
              <div className="flex flex-col items-center gap-1">
                {query.isFetchNextPageError && (
                  <p role="alert" className="text-sm text-muted-foreground">
                    Could not load older headlines.
                  </p>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  aria-disabled={query.isFetchingNextPage}
                  className="aria-disabled:opacity-50 pointer-coarse:h-10"
                  onClick={() => void loadOlder()}
                >
                  {query.isFetchingNextPage && <Loader2 aria-hidden className="animate-spin" />}
                  Load older
                </Button>
              </div>
            )}
            {older && (
              <p role="status" className="sr-only">
                {announcement}
              </p>
            )}
          </div>
        )
      }}
    </QueryStates>
  )
}
