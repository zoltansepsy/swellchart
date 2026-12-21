import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

interface EmptyStateProps {
  icon: LucideIcon
  title: string
  children?: ReactNode
  /** A button or link under the text, e.g. the one thing the user can do next. */
  action?: ReactNode
  /** For panels and lists: less padding, no minimum height. */
  compact?: boolean
}

export function EmptyState({ icon: Icon, title, children, action, compact }: EmptyStateProps) {
  return (
    <div
      className={cn(
        'flex h-full flex-col items-center justify-center gap-3 text-center',
        compact ? 'min-h-0 p-4' : 'min-h-64 p-8',
      )}
    >
      <Icon className={cn('text-muted-foreground', compact ? 'size-6' : 'size-8')} aria-hidden />
      <h2 className="text-base font-medium">{title}</h2>
      {children && <p className="max-w-md text-sm text-muted-foreground">{children}</p>}
      {action}
    </div>
  )
}
