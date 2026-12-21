import { AlertTriangle, Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { describeError } from '@/lib/errors'
import { cn } from '@/lib/utils'

interface ErrorStateProps {
  /** Overrides the title taken from the error. */
  title?: string
  error?: unknown
  /** Shows a "Try again" button. */
  onRetry?: () => void
  retrying?: boolean
  compact?: boolean
}

/** A designed error: what happened, in words, and a way to try again (spec: UX quality bar). */
export function ErrorState({ title, error, onRetry, retrying, compact }: ErrorStateProps) {
  const described = describeError(error)
  return (
    <div
      role="alert"
      className={cn(
        'flex h-full flex-col items-center justify-center gap-3 text-center',
        compact ? 'min-h-0 p-4' : 'min-h-64 p-8',
      )}
    >
      <AlertTriangle
        className={cn('text-destructive', compact ? 'size-6' : 'size-8')}
        aria-hidden
      />
      <h2 className="text-base font-medium">{title ?? described.title}</h2>
      <p className="max-w-md text-sm text-muted-foreground">{described.detail}</p>
      {onRetry && (
        <Button variant="outline" onClick={onRetry} disabled={retrying}>
          {retrying && <Loader2 className="animate-spin" aria-hidden />}
          Try again
        </Button>
      )}
    </div>
  )
}
