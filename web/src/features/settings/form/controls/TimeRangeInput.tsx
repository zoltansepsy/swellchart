import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import type { TimeRangeRaw } from '../fields'
import type { ControlProps } from './types'
import { TOUCH_INPUT } from './types'

/** Off is no quiet hours. Switching on starts at the range the field last had, 23:00–07:00 at first. */
export function TimeRangeInput({
  id,
  spec,
  value,
  onChange,
  disabled,
  invalid,
  describedBy,
}: ControlProps) {
  const range = value as TimeRangeRaw
  return (
    <div className="flex flex-col gap-2">
      <label className="flex items-center gap-2 text-sm">
        <Switch
          id={id}
          checked={range.on}
          onCheckedChange={(on) => onChange({ ...range, on })}
          disabled={disabled}
          aria-describedby={describedBy}
        />
        {range.on ? 'On' : 'Off'}
      </label>
      {range.on && (
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 text-sm text-muted-foreground">
            From
            <Input
              type="time"
              aria-label={`${spec.label}, from`}
              value={range.from}
              onChange={(e) => onChange({ ...range, from: e.target.value })}
              disabled={disabled}
              aria-invalid={invalid || undefined}
              className={`${TOUCH_INPUT} price w-32`}
            />
          </label>
          <label className="flex items-center gap-2 text-sm text-muted-foreground">
            Until
            <Input
              type="time"
              aria-label={`${spec.label}, until`}
              value={range.to}
              onChange={(e) => onChange({ ...range, to: e.target.value })}
              disabled={disabled}
              aria-invalid={invalid || undefined}
              className={`${TOUCH_INPUT} price w-32`}
            />
          </label>
        </div>
      )}
    </div>
  )
}
