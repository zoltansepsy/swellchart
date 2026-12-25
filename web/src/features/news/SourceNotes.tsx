import { TriangleAlert } from 'lucide-react'

import { sourceNote } from '@/features/news/text'
import type { NewsSourceState } from '@/lib/news'

/** The sources that are silent or cannot be read, in words. Nothing when all is well. */
export function SourceNotes({ sources, now }: { sources: NewsSourceState[]; now: Date }) {
  const notes = sources.flatMap((s) => {
    const note = sourceNote(s, now)
    return note ? [{ source: s.source, note }] : []
  })
  if (notes.length === 0) return null
  return (
    <ul
      aria-label="Sources in trouble"
      className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground"
    >
      {notes.map(({ source, note }) => (
        <li key={source} className="flex items-start gap-1">
          <TriangleAlert aria-hidden className="mt-0.5 size-3 shrink-0 text-warning" />
          {note}
        </li>
      ))}
    </ul>
  )
}
