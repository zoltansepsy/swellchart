import { Radio, TriangleAlert } from 'lucide-react'

import { Hint } from '@/components/Hint'
import { label } from '@/features/help/terms'
import { fastNewsNote } from '@/features/news/text'
import type { NewsPage } from '@/lib/news'

/** How the fast source is doing. A break is said, never shown as quiet news. */
export function FastNews({
  fast,
  now,
  stale,
}: {
  fast: NewsPage['fast_news']
  now: Date
  /** The last refresh failed: "connected" is no longer known. */
  stale: boolean
}) {
  const note = fastNewsNote(fast, now)
  if (!note || (stale && !note.broken)) return null
  const Icon = note.broken ? TriangleAlert : Radio
  return (
    <p className="relative flex items-start gap-1 text-xs text-muted-foreground">
      <Icon
        aria-hidden
        className={note.broken ? 'mt-0.5 size-3 shrink-0 text-warning' : 'mt-0.5 size-3 shrink-0'}
      />
      <span>
        <Hint term="fast-news" flow>
          {label('fast-news')}
        </Hint>
        : {note.text}
      </span>
    </p>
  )
}
