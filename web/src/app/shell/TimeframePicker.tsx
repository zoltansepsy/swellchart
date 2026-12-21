import { RadioGroup } from 'radix-ui'

import { Button } from '@/components/ui/button'
import type { Timeframe } from '@/lib/contract'
import { cn } from '@/lib/utils'
import { TIMEFRAMES, useUi } from '@/stores/ui'

/**
 * The five timeframes as a radio group (one tab stop, arrow keys move between them). The digit is
 * a hint for the 1 to 5 shortcut.
 */
export function TimeframePicker({
  orientation = 'horizontal',
}: {
  orientation?: 'horizontal' | 'vertical'
}) {
  const timeframe = useUi((s) => s.timeframe)
  const setTimeframe = useUi((s) => s.setTimeframe)
  return (
    <RadioGroup.Root
      aria-label="Timeframe"
      value={timeframe}
      onValueChange={(value) => setTimeframe(value as Timeframe)}
      orientation={orientation}
      className={cn('flex gap-1', orientation === 'vertical' && 'flex-col')}
    >
      {TIMEFRAMES.map((tf, i) => (
        <RadioGroup.Item key={tf} value={tf} aria-keyshortcuts={String(i + 1)} asChild>
          <Button
            size="sm"
            variant={tf === timeframe ? 'secondary' : 'ghost'}
            className={cn(orientation === 'vertical' && 'justify-between')}
          >
            {tf}
            {orientation === 'vertical' && (
              <kbd aria-hidden className="price text-xs text-muted-foreground">
                {i + 1}
              </kbd>
            )}
          </Button>
        </RadioGroup.Item>
      ))}
    </RadioGroup.Root>
  )
}
