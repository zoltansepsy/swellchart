import { Check, Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'

interface SaveBarProps {
  count: number
  saving: boolean
  saved: boolean
  onDiscard: () => void
}

/** Sticks to the bottom while there are unsaved changes; afterwards says that they were saved. */
export function SaveBar({ count, saving, saved, onDiscard }: SaveBarProps) {
  return (
    <>
      <div role="status" aria-live="polite" className="sr-only">
        {saved && count === 0 ? 'Changes saved.' : ''}
      </div>
      {count > 0 ? (
        <div className="sticky bottom-0 z-10 -mx-px flex flex-wrap items-center justify-between gap-3 rounded-b-lg border-t bg-card px-4 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
          <span className="text-sm">
            {count} unsaved {count === 1 ? 'change' : 'changes'}
          </span>
          <div className="flex gap-2">
            <Button type="button" variant="outline" onClick={onDiscard} disabled={saving}>
              Discard
            </Button>
            <Button type="submit" disabled={saving}>
              {saving && <Loader2 className="animate-spin" aria-hidden />}
              Save changes
            </Button>
          </div>
        </div>
      ) : (
        saved && (
          <p className="flex items-center gap-1.5 px-1 text-sm text-muted-foreground" aria-hidden>
            <Check className="size-4" /> Changes saved.
          </p>
        )
      )}
    </>
  )
}
