import { ChevronDown, ExternalLink, Pencil } from 'lucide-react'
import { useId, useState } from 'react'

import { Button } from '@/components/ui/button'
import { externalHref, listedAs, timeNear, TOPIC_LABELS } from '@/features/news/text'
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
}: {
  headline: Headline
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  const titleId = useId()
  const detailsId = useId()
  const href = externalHref(h.link)
  return (
    // Focusable from code: where "Load older" leaves a keyboard when it is gone.
    <li
      data-headline={h.id}
      tabIndex={-1}
      className="flex flex-col gap-1 rounded-sm py-2 outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <p id={titleId} className="font-medium wrap-anywhere">
        {href ? (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="rounded-sm underline-offset-2 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            {h.title}
            <ExternalLink aria-hidden className="ml-1 inline size-3 text-muted-foreground" />
            <span className="sr-only"> (opens in a new tab)</span>
          </a>
        ) : (
          h.title
        )}
      </p>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span className="price">
          {listedAs(h)} {timeNear(h.listed_at, h.listed_at)}
        </span>
        <span>{h.name}</span>
        <span className="rounded-md border px-1.5">{TOPIC_LABELS[h.topic] ?? 'Other'}</span>
        {!h.live && <span>Not received live</span>}
        {h.edited_at && (
          <span className="flex items-center gap-1 font-medium text-foreground">
            <Pencil aria-hidden className="size-3" />
            Edit seen {timeNear(h.edited_at, h.listed_at)}
          </span>
        )}
        <Button
          variant="ghost"
          size="xs"
          className="ml-auto"
          aria-expanded={open}
          aria-controls={open ? detailsId : undefined}
          aria-describedby={titleId}
          onClick={() => setOpen(!open)}
        >
          Details
          <ChevronDown aria-hidden className={cn(open && 'rotate-180')} />
        </Button>
      </div>
      {open && <Details headline={h} id={detailsId} />}
    </li>
  )
}
