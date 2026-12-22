import { Loader2, TriangleAlert } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { LOST_CONTACT } from '@/features/copilot/panel/failures'
import { CountNote, Note, Question } from '@/features/copilot/panel/Message'
import { TOUCH_HEIGHT } from '@/features/copilot/touch'
import { useNow } from '@/hooks/useNow'
import { formatClock } from '@/lib/format'
import type { Turn } from '@/stores/copilot'

function Elapsed({ since }: { since: number }) {
  const seconds = Math.max(0, Math.floor((useNow(1000) - since) / 1000))
  if (seconds >= 600) return null
  return (
    <span aria-hidden className="price">
      {' '}
      {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}
    </span>
  )
}

/** Failures after which the server may already have counted the message. */
const MAY_HAVE_COUNTED = ['offline', 'lost', 'service']

interface PendingTurnProps {
  turn: Turn
  onAskAgain: () => void
  onEdit: () => void
}

/** A question whose answer is not here yet: waiting, being looked for, or failed. */
export function PendingTurn({ turn, onAskAgain, onEdit }: PendingTurnProps) {
  return (
    <>
      <Question
        label={`You, ${formatClock(new Date(turn.askedAt).toISOString())}`}
        content={turn.message}
        topic={turn.topic}
      />
      {turn.state === 'waiting' && (
        <div className="flex items-start gap-2 text-sm text-muted-foreground">
          <Loader2
            className="mt-0.5 size-4 shrink-0 animate-spin motion-reduce:animate-none"
            aria-hidden
          />
          <p>
            Checking the app&apos;s data. This can take a minute or two; you can close this panel
            and the answer will be here.
            <Elapsed since={turn.askedAt} />
          </p>
        </div>
      )}
      {turn.state === 'checking' && (
        <div className="flex flex-col items-start gap-1.5">
          <Note icon={Loader2}>{LOST_CONTACT}</Note>
          <Button variant="outline" size="sm" className={TOUCH_HEIGHT} onClick={onAskAgain}>
            Ask again
          </Button>
          <CountNote />
        </div>
      )}
      {turn.state === 'failed' && turn.failure && (
        <div className="flex flex-col items-start gap-1.5">
          <Note icon={TriangleAlert} tone="text-warning">
            {turn.failure.message}
          </Note>
          <div className="flex gap-2">
            {turn.failure.retry && (
              <Button variant="outline" size="sm" className={TOUCH_HEIGHT} onClick={onAskAgain}>
                {turn.failure.kind === 'lost' ? 'Ask again' : 'Try again'}
              </Button>
            )}
            <Button variant="ghost" size="sm" className={TOUCH_HEIGHT} onClick={onEdit}>
              Edit question
            </Button>
          </div>
          {turn.failure.retry && MAY_HAVE_COUNTED.includes(turn.failure.kind) && <CountNote />}
        </div>
      )}
    </>
  )
}
