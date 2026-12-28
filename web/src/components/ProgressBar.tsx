import { cn } from '@/lib/utils'

interface ProgressBarProps {
  /** 0 to 1. */
  value: number
  label: string
  className?: string
}

/** A bar of work done. The percentage is rounded down, so 100% means finished. */
export function ProgressBar({ value, label, className }: ProgressBarProps) {
  const percent = Math.floor(Math.min(1, Math.max(0, value)) * 100 + 1e-6)
  return (
    <span
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      className={cn('flex items-center gap-2', className)}
    >
      <span aria-hidden className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-muted">
        <span className="block h-full rounded-full bg-primary" style={{ width: `${percent}%` }} />
      </span>
      <span aria-hidden className="price w-20 text-right text-xs text-muted-foreground">
        {percent}% done
      </span>
    </span>
  )
}
