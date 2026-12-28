import { RadioGroup } from 'radix-ui'
import { useId } from 'react'

import { Button } from '@/components/ui/button'
import { label } from '@/features/help/terms'
import { useUi, type PivotChoice } from '@/stores/ui'

const CHOICES: { value: PivotChoice; label: string }[] = [
  { value: 'off', label: 'Off' },
  { value: 'coarse', label: 'Coarse' },
  { value: 'medium', label: 'Medium' },
  { value: 'fine', label: 'Fine' },
]

/** Swing pivots on the chart: off, or one sensitivity. One tab stop, arrow keys move inside. */
export function PivotPicker() {
  const value = useUi((s) => s.pivotSensitivity)
  const set = useUi((s) => s.setPivotSensitivity)
  const captionId = useId()
  return (
    <div className="flex flex-col gap-1">
      <span id={captionId} className="px-1 text-xs text-muted-foreground">
        {label('swing')}s
      </span>
      <RadioGroup.Root
        aria-labelledby={captionId}
        value={value}
        onValueChange={(next) => set(next as PivotChoice)}
        orientation="horizontal"
        className="flex flex-wrap gap-1"
      >
        {CHOICES.map((c) => (
          <RadioGroup.Item key={c.value} value={c.value} asChild>
            <Button size="xs" variant={c.value === value ? 'secondary' : 'ghost'}>
              {c.label}
            </Button>
          </RadioGroup.Item>
        ))}
      </RadioGroup.Root>
    </div>
  )
}
