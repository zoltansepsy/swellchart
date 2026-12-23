import { Loader2 } from 'lucide-react'
import { useRef } from 'react'

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { useCancelBacktest } from '@/features/backtests/api'
import { errorMessage } from '@/features/settings/messages'
import { useNow } from '@/hooks/useNow'
import { ApiError } from '@/lib/api'
import { countText, durationText, type Backtest } from '@/lib/backtests'

function consequence(run: Backtest, now: number): string {
  if (run.status === 'queued' && run.chunks.length === 0) {
    return 'It has not started yet. It is taken off the queue.'
  }
  const done = run.chunks.filter((c) => c.status === 'succeeded').length
  const total = run.chunks_total || run.chunks.length
  const since = run.started_at ? Math.max(0, now - Date.parse(run.started_at)) / 1000 : null
  const running =
    since === null ? 'It has been running' : `It has been running for ${durationText(since)}`
  return `${running} and ${done} of ${countText(total, 'year')} are finished. Nothing of it is kept: a report needs every year, and a new run starts from the beginning.`
}

export function CancelDialog({
  run,
  open,
  onOpenChange,
}: {
  run: Backtest
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const cancel = useCancelBacktest()
  const now = useNow(60_000)
  const sent = useRef(false)
  // A 409 says the run has ended meanwhile: the reread page shows how.
  const ended = cancel.error instanceof ApiError && cancel.error.status === 409

  const change = (next: boolean) => {
    if (!next && cancel.isPending) return
    if (!next) {
      cancel.reset()
      sent.current = false
    }
    onOpenChange(next)
  }
  const confirm = () => {
    if (sent.current) return
    sent.current = true
    cancel.mutate(run.id, {
      onSuccess: () => onOpenChange(false),
      onError: (error) => {
        sent.current = false
        if (error instanceof ApiError && error.status === 409) onOpenChange(false)
      },
    })
  }

  return (
    <AlertDialog open={open} onOpenChange={change}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Cancel backtest #{run.id}?</AlertDialogTitle>
          <AlertDialogDescription>{consequence(run, now)}</AlertDialogDescription>
        </AlertDialogHeader>
        {cancel.isError && !ended && (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(cancel.error)}
          </p>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={cancel.isPending}>
            {run.status === 'queued' ? 'Keep waiting' : 'Keep running'}
          </AlertDialogCancel>
          <Button variant="destructive" onClick={confirm} disabled={cancel.isPending}>
            {cancel.isPending && <Loader2 className="animate-spin" aria-hidden />}
            Cancel backtest
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
