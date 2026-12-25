import { Loader2, Newspaper } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import type { useNews } from '@/features/news/api'
import { HeadlineItem } from '@/features/news/HeadlineItem'
import { SourceNotes } from '@/features/news/SourceNotes'
import { dayHeading } from '@/features/news/text'
import { ApiError } from '@/lib/api'
import { formatClock } from '@/lib/format'
import type { Headline, NewsFilter } from '@/lib/news'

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

interface NewsListProps {
  query: ReturnType<typeof useNews>
  filter: NewsFilter
  onShowAll: () => void
  /** The screen loads older pages; the drawer shows the newest only. */
  older?: boolean
  /** The entry shown expanded, for stories. */
  openId?: number
  compact?: boolean
}

export function NewsList({ query, filter, onShowAll, older, openId, compact }: NewsListProps) {
  const filtered = filter.topic !== null || filter.source !== null
  const list = useRef<HTMLDivElement>(null)
  /** What the last "Load older" brought, for those who do not see it arrive. */
  const [announcement, setAnnouncement] = useState('')
  /** The entry that takes the focus when the button goes away from under it. */
  const [focusId, setFocusId] = useState<number | null>(null)
  useEffect(() => {
    if (focusId === null) return
    const entry = list.current?.querySelector<HTMLElement>(`[data-headline="${focusId}"]`)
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
        return (
          <div ref={list} className="flex flex-col gap-2">
            {query.isRefetchError && (
              <p role="status" className="text-xs text-muted-foreground">
                Could not refresh. Shown as read at {formatClock(first.as_of, new Date())}.
              </p>
            )}
            <SourceNotes sources={first.sources} now={now} />
            {days.length === 0 && (
              <EmptyState
                icon={Newspaper}
                compact={compact}
                title={filtered ? 'No headlines match these filters' : 'No headlines yet'}
                action={
                  filtered ? (
                    <Button variant="outline" size="sm" onClick={onShowAll}>
                      Show all
                    </Button>
                  ) : undefined
                }
              >
                {filtered ? undefined : 'They appear here as the sources are read.'}
              </EmptyState>
            )}
            {days.map(({ day, headlines }) => (
              <section key={day} aria-label={day}>
                <h2 className="text-sm font-medium text-muted-foreground">{day}</h2>
                <ul className="divide-y">
                  {headlines.map((h) => (
                    <HeadlineItem key={h.id} headline={h} defaultOpen={h.id === openId} />
                  ))}
                </ul>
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
                  className="aria-disabled:opacity-50"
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
