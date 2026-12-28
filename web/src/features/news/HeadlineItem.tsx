import { ChevronDown, ExternalLink, Pencil } from 'lucide-react'
import { useId, useState } from 'react'

import { Hint } from '@/components/Hint'
import { Button } from '@/components/ui/button'
import { label } from '@/features/help/terms'
import {
  externalHref,
  listedAs,
  openWords,
  saidBy,
  shortened,
  timeNear,
  TOPIC_LABELS,
} from '@/features/news/text'
import type { Headline } from '@/lib/news'
import { cn } from '@/lib/utils'

function Details({ headline: h, id }: { headline: Headline; id: string }) {
  return (
    <div id={id} className="flex flex-col gap-1 pt-1 text-sm">
      {h.summary && <p className="wrap-anywhere">{h.summary}</p>}
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 text-muted-foreground">
        <dt>Published</dt>
        <dd>{h.published_at ? timeNear(h.published_at, h.listed_at) : 'No time given'}</dd>
        <dt>{h.live ? 'Received' : 'First read'}</dt>
        <dd>{timeNear(h.received_at, h.listed_at)}</dd>
        {h.edited_at && (
          <>
            <dt>Edit seen</dt>
            <dd>{timeNear(h.edited_at, h.listed_at)}</dd>
          </>
        )}
      </dl>
      {h.edited_at && (
        <p className="text-muted-foreground">
          The headline shown is the wording seen at {timeNear(h.edited_at, h.listed_at)}, not the
          one that arrived first ({h.versions} versions).
        </p>
      )}
      {!h.live && (
        <p className="text-muted-foreground">Not received live: it was not seen as it came out.</p>
      )}
    </div>
  )
}

/** One entry of one source. Everything from the feed is text, never markup. */
export function HeadlineItem({
  headline: h,
  defaultOpen = false,
  onOpen,
}: {
  headline: Headline
  defaultOpen?: boolean
  /** The reader opened something in this row: it must not be folded away. */
  onOpen?: (id: number) => void
}) {
  const [open, setOpen] = useState(defaultOpen)
  const [whole, setWhole] = useState(false)
  const titleId = useId()
  const detailsId = useId()
  const href = externalHref(h.link)
  const post = h.kind === 'post'
  // Posts are long at times: the start of one, and "Show all".
  const short = post ? shortened(h.title) : null
  const toggle = (next: boolean, set: (value: boolean) => void) => {
    if (next) onOpen?.(h.id)
    set(next)
  }
  return (
    // Focusable from code: where "Load older" leaves a keyboard when it is gone.
    <li
      data-headline={h.id}
      tabIndex={-1}
      className="flex flex-col gap-1 py-2 outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <p id={titleId} className={cn('wrap-anywhere', !post && 'font-medium')}>
        {whole ? h.title : (short ?? h.title)}
      </p>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span className="price">
          {listedAs(h)} {timeNear(h.listed_at, h.listed_at)}
        </span>
        <span className="wrap-anywhere">
          {saidBy(h)}
          {h.official && ' · Official account'}
        </span>
        <span className="rounded-md border px-1.5">{TOPIC_LABELS[h.topic] ?? 'Other'}</span>
        {!h.live && <Hint term="not-live">{label('not-live')}</Hint>}
        {h.edited_at && (
          <span className="flex items-center gap-1 font-medium text-foreground">
            <Pencil aria-hidden className="size-3" />
            Edit seen {timeNear(h.edited_at, h.listed_at)}
          </span>
        )}
        <span className="ml-auto flex items-center gap-1">
          {short !== null && (
            <Button
              variant="ghost"
              size="xs"
              className="pointer-coarse:h-10"
              aria-describedby={titleId}
              onClick={() => toggle(!whole, setWhole)}
            >
              {whole ? 'Show less' : 'Show all'}
            </Button>
          )}
          <Button
            variant="ghost"
            size="xs"
            className="pointer-coarse:h-10"
            aria-expanded={open}
            aria-controls={open ? detailsId : undefined}
            aria-describedby={titleId}
            onClick={() => toggle(!open, setOpen)}
          >
            Details
            <ChevronDown aria-hidden className={cn(open && 'rotate-180')} />
          </Button>
          {href && (
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              aria-describedby={titleId}
              className="inline-flex items-center gap-1 rounded-sm px-1 underline underline-offset-2 outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 pointer-coarse:min-h-10"
            >
              {openWords(href)}
              <ExternalLink aria-hidden className="size-3" />
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
          )}
        </span>
      </div>
      {open && <Details headline={h} id={detailsId} />}
    </li>
  )
}
