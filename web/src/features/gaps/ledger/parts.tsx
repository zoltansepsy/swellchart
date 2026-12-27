import { ArrowDown, ArrowUp } from 'lucide-react'

import {
  DIRECTION_ARROW,
  directionWord,
  formatFillPct,
  kindLabel,
  kindTitle,
  statusInfo,
} from '@/features/gaps/format'
import type { Gap } from '@/lib/gaps'
import { cn } from '@/lib/utils'

/** Kind label with a token-coloured outline (no tinted fill under the text) and the direction. */
export function KindBadge({ gap }: { gap: Gap }) {
  const fvg = gap.kind === 'fvg'
  return (
    <span className="inline-flex items-center gap-1.5">
      <span
        title={kindTitle(gap)}
        className={cn(
          'rounded-sm border px-1.5 py-0.5 text-xs',
          fvg ? 'border-gap-fvg/40 text-gap-fvg' : 'border-gap-cme/40 text-gap-cme',
        )}
      >
        {kindLabel(gap)}
      </span>
      {gap.direction && (
        <>
          <span aria-hidden>{DIRECTION_ARROW[gap.direction]}</span>
          <span className="text-xs text-muted-foreground">{directionWord(gap.direction)}</span>
        </>
      )}
    </span>
  )
}

export function StatusLabel({ gap }: { gap: Pick<Gap, 'status' | 'tracked'> }) {
  const { label, icon: Icon, muted, title } = statusInfo(gap)
  return (
    <span
      title={title}
      className={cn('inline-flex items-center gap-1', muted && 'text-muted-foreground')}
    >
      <Icon className="size-3.5" aria-hidden />
      {label}
    </span>
  )
}

/** The fill share as text and a small decorative bar. */
export function FillCell({ gap, bar = true }: { gap: Gap; bar?: boolean }) {
  if (!gap.tracked) return <span className="text-muted-foreground">—</span>
  return (
    <span className="inline-flex items-center justify-end gap-2">
      {bar && (
        <span aria-hidden className="h-1.5 w-8 overflow-hidden rounded-full bg-muted">
          <span
            className="block h-full bg-gap-cme"
            style={{ width: `${Math.round(gap.fill_pct * 100)}%` }}
          />
        </span>
      )}
      <span>{formatFillPct(gap.fill_pct)}</span>
    </span>
  )
}

export function DistanceCell({
  gap,
  decimals = 2,
  word = false,
}: {
  gap: Pick<Gap, 'distance_pct'>
  decimals?: number
  /** Says "above" or "below" next to the arrow, where there is room for it. */
  word?: boolean
}) {
  if (gap.distance_pct === null) return <span className="text-muted-foreground">—</span>
  const above = gap.distance_pct > 0
  const at = gap.distance_pct === 0
  const text = `${Math.abs(gap.distance_pct * 100).toFixed(decimals)}%`
  return (
    <span className="inline-flex items-center gap-1">
      {at ? null : above ? (
        <ArrowUp className="size-3" aria-hidden />
      ) : (
        <ArrowDown className="size-3" aria-hidden />
      )}
      {text}
      {word ? (
        <>
          {at ? ' at price' : above ? ' above' : ' below'}
          {!at && <span className="sr-only"> price</span>}
        </>
      ) : (
        <span className="sr-only">
          {at ? ' at price' : above ? ' above price' : ' below price'}
        </span>
      )}
    </span>
  )
}
