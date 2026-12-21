import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { TIMEFRAMES, useUi } from '@/stores/ui'

/** The five timeframes as a radio group; the digit is a hint for the 1 to 5 shortcut. */
export function TimeframePicker({
  orientation = 'horizontal',
}: {
  orientation?: 'horizontal' | 'vertical'
}) {
  const timeframe = useUi((s) => s.timeframe)
  const setTimeframe = useUi((s) => s.setTimeframe)
  return (
    <div
      role="radiogroup"
      aria-label="Timeframe"
      className={cn('flex gap-1', orientation === 'vertical' && 'flex-col')}
    >
      {TIMEFRAMES.map((tf, i) => (
        <Button
          key={tf}
          role="radio"
          aria-checked={tf === timeframe}
          aria-keyshortcuts={String(i + 1)}
          size="sm"
          variant={tf === timeframe ? 'secondary' : 'ghost'}
          className={cn(orientation === 'vertical' && 'justify-between')}
          onClick={() => setTimeframe(tf)}
        >
          {tf}
          {orientation === 'vertical' && (
            <kbd aria-hidden className="price text-xs text-muted-foreground">
              {i + 1}
            </kbd>
          )}
        </Button>
      ))}
    </div>
  )
}
