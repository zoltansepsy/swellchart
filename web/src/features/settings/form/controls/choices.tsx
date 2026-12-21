import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { Switch } from '@/components/ui/switch'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { CANDLE_TIMEFRAMES, type Option } from '../fields'
import type { ControlProps } from './types'
import { TOUCH_INPUT } from './types'

export function ToggleInput({
  id,
  value,
  onChange,
  disabled,
  describedBy,
  label,
}: Pick<ControlProps, 'id' | 'value' | 'onChange' | 'disabled' | 'describedBy'> & {
  label: string
}) {
  return (
    <Switch
      id={id}
      checked={value === true}
      onCheckedChange={onChange}
      disabled={disabled}
      aria-label={label}
      aria-describedby={describedBy}
    />
  )
}

interface SelectProps {
  id?: string
  options: Option[]
  value: string
  onChange: (value: string) => void
  disabled?: boolean
  invalid?: boolean
  describedBy?: string
  label?: string
  className?: string
}

export function SelectInput({
  id,
  options,
  value,
  onChange,
  disabled,
  invalid,
  describedBy,
  label,
  className,
}: SelectProps) {
  return (
    <Select value={value} onValueChange={onChange} disabled={disabled}>
      <SelectTrigger
        id={id}
        aria-label={label}
        aria-invalid={invalid || undefined}
        aria-describedby={describedBy}
        className={`${TOUCH_INPUT} w-full ${className ?? ''}`}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((o) => (
          <SelectItem key={o.value} value={o.value}>
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

/** Two or three options side by side. */
export function SegmentedInput({
  id,
  options,
  value,
  onChange,
  disabled,
  label,
  describedBy,
}: Omit<SelectProps, 'invalid' | 'className'>) {
  return (
    <ToggleGroup
      id={id}
      type="single"
      variant="outline"
      spacing={0}
      value={value}
      // Clicking the chosen option again would deselect it: a setting always has a value.
      onValueChange={(next) => next && onChange(next)}
      disabled={disabled}
      aria-label={label}
      aria-describedby={describedBy}
    >
      {options.map((o) => (
        <ToggleGroupItem key={o.value} value={o.value} className="h-10 px-3 md:h-8">
          {o.label}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  )
}

export function TimeframeSetInput({
  id,
  spec,
  value,
  onChange,
  disabled,
  describedBy,
}: ControlProps) {
  return (
    <ToggleGroup
      id={id}
      type="multiple"
      variant="outline"
      spacing={0}
      value={Array.isArray(value) ? (value as string[]) : []}
      onValueChange={onChange}
      disabled={disabled}
      aria-label={spec.label}
      aria-describedby={describedBy}
      className="flex-wrap"
    >
      {CANDLE_TIMEFRAMES.map((tf) => (
        <ToggleGroupItem key={tf} value={tf} className="price h-10 px-3 md:h-8">
          {tf}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  )
}
