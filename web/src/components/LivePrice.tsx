import { ArrowDown, ArrowUp } from 'lucide-react'
import { useState } from 'react'

import { formatPrice } from '@/lib/format'
import { cn } from '@/lib/utils'

interface LivePriceProps {
  value: number | null | undefined
  decimals: number
  className?: string
}

type Direction = 'up' | 'down' | 'flat'

/**
 * A price that flashes for 300 ms when it changes, with a direction arrow so the change is not
 * only a colour (spec: Visual language). It does not flash on the first value.
 */
export function LivePrice({ value, decimals, className }: LivePriceProps) {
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
  return (
    <span className={cn('price inline-flex items-center gap-1', className)} data-direction={dir}>
      {dir === 'up' && <ArrowUp className="size-3 text-bull" aria-hidden />}
      {dir === 'down' && <ArrowDown className="size-3 text-bear" aria-hidden />}
      {dir === 'flat' && <span className="size-3" aria-hidden />}
      <span
        key={count}
        className={cn(
          'rounded-sm px-0.5',
          dir === 'up' && 'animate-flash-up',
          dir === 'down' && 'animate-flash-down',
        )}
      >
        {formatPrice(value, decimals)}
      </span>
    </span>
  )
}
