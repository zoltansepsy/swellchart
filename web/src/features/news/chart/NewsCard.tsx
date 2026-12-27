import { ExternalLink, X } from 'lucide-react'
import { useEffect, useRef, type CSSProperties } from 'react'
import { Link } from 'react-router'

import { Button } from '@/components/ui/button'
import { externalHref, TOPIC_LABELS } from '@/features/news/text'
import { formatClock } from '@/lib/format'
import type { NewsMark } from '@/lib/news'

/** More than this are on the News screen. */
export const CARD_LIMIT = 8

/**
 * The headlines of a news mark. Everything from the feed is text, never markup. `focus` moves the
 * keyboard into the card when it opens.
 */
export function NewsCard({
  marks,
  asOf,
  officialOnly,
  since,
  style,
  focus,
  onClose,
}: {
  /** Newest first. */
  marks: readonly NewsMark[]
  asOf: string
  officialOnly: boolean
  /** From when on the marks are complete. */
  since: string | null
  style: CSSProperties
  focus: boolean
  onClose: () => void
}) {
  const card = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (focus) card.current?.focus()
  }, [focus])
  const now = new Date(asOf)
  const more = marks.length - CARD_LIMIT
  return (
    <div
      ref={card}
      role="dialog"
      aria-label="News headlines"
      data-testid="news-card"
      tabIndex={-1}
      style={style}
      className="absolute z-30 flex flex-col gap-1 overflow-y-auto rounded-md border bg-popover p-2 text-xs text-popover-foreground shadow-md outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <div className="flex items-center justify-between gap-2">
        <p className="font-medium">{officialOnly ? 'News from official sources' : 'News'}</p>
        <Button variant="ghost" size="icon-xs" aria-label="Close" onClick={onClose}>
          <X aria-hidden />
        </Button>
      </div>
      {marks.length === 0 ? (
        <p className="text-muted-foreground">No news marks in view.</p>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {marks.slice(0, CARD_LIMIT).map((mark) => {
            const href = externalHref(mark.link)
            return (
              <li key={mark.id}>
                <p className="price text-muted-foreground">
                  {formatClock(mark.at, now)} · {mark.name} · {TOPIC_LABELS[mark.topic] ?? 'Other'}
                </p>
                <p className="font-medium wrap-anywhere">
                  {href ? (
                    <a
                      href={href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="rounded-sm underline-offset-2 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
                    >
                      {mark.title}
                      <ExternalLink
                        aria-hidden
                        className="ml-1 inline size-3 text-muted-foreground"
                      />
                      <span className="sr-only"> (opens in a new tab)</span>
                    </a>
                  ) : (
                    mark.title
                  )}
                </p>
                {mark.edited_at && (
                  <p className="text-muted-foreground">
                    Edit seen {formatClock(mark.edited_at, now)}: the wording is newer than the
                    time.
                  </p>
                )}
              </li>
            )
          })}
        </ul>
      )}
      {more > 0 && (
        <Link to="/news" className="rounded-sm underline underline-offset-2">
          and {more} more
        </Link>
      )}
      <p className="text-muted-foreground">
        {since && `News marks start ${formatClock(since, now)}. `}Context, not a signal.
      </p>
    </div>
  )
}
