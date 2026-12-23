import { CheckCircle2, Info, TriangleAlert } from 'lucide-react'
import type { ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { CitationChip } from '@/features/copilot/panel/CitationChip'
import { CitationScope } from '@/features/copilot/panel/CitationScope'
import { Markdown } from '@/features/copilot/panel/Markdown'
import { RenderBoundary } from '@/features/copilot/RenderBoundary'
import { TOUCH_HEIGHT } from '@/features/copilot/touch'
import type { CopilotMessage, CopilotRef, NumberCheck } from '@/lib/copilot'
import { formatClock } from '@/lib/format'

/** The user's own words, as typed, in a bubble on the right. */
export function Question({
  content,
  topic,
  label,
  id,
}: {
  content: string
  topic: CopilotRef | null
  label: string
  id?: number
}) {
  return (
    <article aria-label={label} data-message={id} className="flex flex-col items-end gap-1">
      <CitationScope>
        {topic && (
          <p className="flex items-center gap-1 text-xs text-muted-foreground">
            About <CitationChip kind={topic.kind} id={topic.id} />
          </p>
        )}
        <p className="max-w-[90%] rounded-lg bg-secondary px-3 py-2 text-sm break-words whitespace-pre-wrap">
          {content}
        </p>
      </CitationScope>
    </article>
  )
}

export function Note({ icon: Icon, tone, children }: NoteProps) {
  return (
    <p className={`flex items-start gap-1.5 text-xs ${tone ?? 'text-muted-foreground'}`}>
      <Icon className="mt-0.5 size-3.5 shrink-0" aria-hidden />
      <span>{children}</span>
    </p>
  )
}

interface NoteProps {
  icon: typeof Info
  tone?: string
  children: ReactNode
}

/** Under a button that sends a question the server has already counted, or may have. */
export function CountNote() {
  return <p className="text-xs text-muted-foreground">Asking again counts as another message.</p>
}

function CheckNote({ check }: { check: NumberCheck }) {
  if (check.status === 'stripped') {
    const n = check.removed.length
    return (
      <Note icon={TriangleAlert} tone="text-warning">
        {check.note ?? "Some numbers could not be matched to the app's data and were removed."}
        {n > 0 && ` ${n} removed.`}
      </Note>
    )
  }
  if (check.status === 'skipped') return null
  return <Note icon={CheckCircle2}>Numbers checked against the app&apos;s data</Note>
}

/** An answer the renderer cannot draw still reads, as plain text. */
function Answer({ content }: { content: string }) {
  return (
    <RenderBoundary
      fallback={() => <p className="text-sm break-words whitespace-pre-wrap">{content}</p>}
    >
      <Markdown content={content} />
    </RenderBoundary>
  )
}

export function Reply({
  message,
  onAskAgain,
}: {
  message: CopilotMessage
  /** For an incomplete answer: sends its question again. */
  onAskAgain?: () => void
}) {
  return (
    <article
      aria-label={`Copilot, ${formatClock(message.created_at)}`}
      data-message={message.id}
      className="flex min-w-0 flex-col gap-2"
    >
      <CitationScope>
        {message.status === 'refused' ? (
          <div className="flex items-start gap-1.5">
            <Info className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
            <Answer content={message.content} />
          </div>
        ) : (
          <Answer content={message.content} />
        )}
        {message.status === 'incomplete' && (
          <div className="flex flex-col items-start gap-1.5">
            <Note icon={TriangleAlert} tone="text-warning">
              This answer is incomplete.
            </Note>
            {onAskAgain && (
              <>
                <Button variant="outline" size="sm" className={TOUCH_HEIGHT} onClick={onAskAgain}>
                  Ask again
                </Button>
                <CountNote />
              </>
            )}
          </div>
        )}
        {message.status !== 'refused' && message.number_check && (
          <CheckNote check={message.number_check} />
        )}
      </CitationScope>
    </article>
  )
}
