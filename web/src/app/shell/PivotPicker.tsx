import { RadioGroup } from 'radix-ui'
import { useId } from 'react'

import { Button } from '@/components/ui/button'
import { LayerSample } from '@/features/chart/layers/LayerSample'
import { useTermText } from '@/features/help/loadTermTexts'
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
  const hintId = useId()
  const hint = useTermText('swing', true).text?.hint
  return (
    <div className="flex flex-col gap-1">
      <div className="grid grid-cols-[1.75rem_1fr] items-center gap-x-2 px-1">
        <LayerSample term="swing" />
        <span className="min-w-0">
          <span id={captionId} className="block text-sm">
            {label('swing')}s
          </span>
          <span id={hintId} className="block text-xs text-muted-foreground">
            {hint}
          </span>
        </span>
      </div>
      <RadioGroup.Root
        aria-labelledby={captionId}
        aria-describedby={hintId}
        value={value}
        onValueChange={(next) => set(next as PivotChoice)}
        orientation="horizontal"
        className="flex flex-wrap gap-1 pl-9"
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
