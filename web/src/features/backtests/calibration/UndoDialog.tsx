import { Loader2 } from 'lucide-react'
import { useId, useRef, useState } from 'react'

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
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { useRevert, useWeightsInForce } from '@/features/backtests/api'
import { afterUndo, comesBack, weightChanges } from '@/features/backtests/calibration/texts'
import { WeightsTable } from '@/features/backtests/calibration/WeightsTable'
import { errorMessage } from '@/features/settings/messages'
import { useReturnFocus } from '@/hooks/useReturnFocus'
import { ApiError } from '@/lib/api'
import type { CalibrationChange } from '@/lib/calibration'

function errorText(error: unknown): string {
  const message = errorMessage(error)
  if (error instanceof ApiError && error.status === 409 && message.includes('keep_weights')) {
    return 'The guideline weights were edited by hand since the last change. Switch on “Keep the guideline weights as they are now” to undo only the curves.'
  }
  return message
}

export function UndoDialog({
  history,
  openedAt,
  onClose,
}: {
  /** The history as it was when the dialog opened, newest first; null: closed. */
  history: CalibrationChange[] | null
  /** When the dialog opened, in milliseconds. */
  openedAt: number
  onClose: () => void
}) {
  const revert = useRevert()
  const [keep, setKeep] = useState(false)
  const sent = useRef(false)
  const returnFocus = useReturnFocus(history !== null)
  const switchId = useId()
  const newest = history?.[0]
  const back = history ? comesBack(history) : null
  // Kept weights are whatever is in force, which may have been edited since the last change.
  const now = useWeightsInForce(history && keep ? openedAt : null)
  const reading = keep && !now.weights && !now.failed
  const message = revert.isError ? errorText(revert.error) : null
  // A 409 about the weights can be answered by the switch; any other means: look again.
  const stale =
    revert.error instanceof ApiError &&
    revert.error.status === 409 &&
    !errorMessage(revert.error).includes('keep_weights')

  const close = () => {
    if (revert.isPending) return
    revert.reset()
    sent.current = false
    setKeep(false)
    onClose()
  }
  const confirm = () => {
    if (sent.current || !newest || reading) return
    sent.current = true
    revert.mutate(
      { expected_current: newest.id, keep_weights: keep },
      {
        onSuccess: () => {
          sent.current = false
          revert.reset()
          setKeep(false)
          onClose()
        },
        onError: () => {
          sent.current = false
        },
      },
    )
  }

  const altered = newest && weightChanges(newest.weights_after, newest.weights_before).length > 0

  return (
    <AlertDialog open={history !== null} onOpenChange={(open) => !open && close()}>
      <AlertDialogContent
        className="max-h-[85dvh] grid-rows-[minmax(0,1fr)] data-[size=default]:sm:max-w-md"
        onCloseAutoFocus={returnFocus}
      >
        {/* Scrolls by itself, so the buttons below stay in sight. */}
        <AlertDialogHeader className="scroll-shadow min-h-0 overflow-y-auto" tabIndex={0}>
          <AlertDialogTitle>Undo the last change?</AlertDialogTitle>
          <AlertDialogDescription asChild>
            <div className="flex flex-col gap-2">
              {history && <p>{afterUndo(history)}</p>}
              {keep && (
                <>
                  <p>The guideline weights stay as they are.</p>
                  {reading && <p role="status">Reading them…</p>}
                  {now.failed && back && (
                    <p>
                      They could not be read. If they differ from those the calibration was fitted
                      with, it shows no figure until they match.
                    </p>
                  )}
                  {now.weights &&
                    back &&
                    weightChanges(now.weights, back.weights_after).length > 0 && (
                      <p>
                        They differ from those of the calibration that comes back, so it will show
                        no figure until they match.
                      </p>
                    )}
                </>
              )}
              {!keep && newest && altered && (
                <>
                  <p>The guideline weights go back too:</p>
                  <WeightsTable
                    from={newest.weights_after}
                    to={newest.weights_before}
                    fromLabel="Now"
                    toLabel="After"
                  />
                </>
              )}
            </div>
          </AlertDialogDescription>
        </AlertDialogHeader>
        <div className="flex items-center gap-2">
          <Switch id={switchId} checked={keep} onCheckedChange={setKeep} />
          <Label htmlFor={switchId}>Keep the guideline weights as they are now</Label>
        </div>
        {message && (
          <p role="alert" className="text-sm text-destructive">
            {message}
          </p>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={revert.isPending}>Cancel</AlertDialogCancel>
          <Button onClick={confirm} disabled={revert.isPending || stale || reading}>
            {revert.isPending && <Loader2 className="animate-spin" aria-hidden />}
            Undo for everyone
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
