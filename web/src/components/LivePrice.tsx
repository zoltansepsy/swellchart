import { ArrowDown, ArrowUp } from 'lucide-react'
import { useState } from 'react'

import { formatPrice } from '@/lib/format'
import { cn } from '@/lib/utils'

interface LivePriceProps {
  value: number | null | undefined
  decimals: number
  className?: string
  /** The number starts at the left edge, in line with its name above; the arrow follows it. */
  flush?: boolean
  /** Only the flash: where another arrow stands beside the price. */
  noArrow?: boolean
}

type Direction = 'up' | 'down' | 'flat'

/**
 * A price that flashes for 300 ms when it changes, with a direction arrow so the change is not
 * only a colour (spec: Visual language). It does not flash on the first value.
 */
export function LivePrice({
  value,
  decimals,
  className,
  flush = false,
  noArrow = false,
}: LivePriceProps) {
  const [shown, setShown] = useState(value)
  const [flash, setFlash] = useState<{ dir: Direction; count: number }>({ dir: 'flat', count: 0 })

  // Derived during render (React's pattern for "previous value"): compare with what was shown.
  if (value !== shown) {
    setShown(value)
    if (typeof value === 'number' && typeof shown === 'number') {
      setFlash((f) => ({ dir: value > shown ? 'up' : 'down', count: f.count + 1 }))
    }
  }

  const { dir, count } = flash
  const arrow = (
    <>
      {dir === 'up' && <ArrowUp className="size-3 text-bull" aria-hidden />}
      {dir === 'down' && <ArrowDown className="size-3 text-bear" aria-hidden />}
      {dir === 'flat' && <span className="size-3" aria-hidden />}
    </>
  )
  return (
    <span className={cn('price inline-flex items-center gap-1', className)} data-direction={dir}>
      {!flush && !noArrow && arrow}
      <span
        key={count}
        className={cn(
          'rounded-sm',
          !flush && 'px-0.5',
          dir === 'up' && 'animate-flash-up',
          dir === 'down' && 'animate-flash-down',
        )}
      >
        {formatPrice(value, decimals)}
      </span>
      {flush && !noArrow && arrow}
    </span>
  )
}
