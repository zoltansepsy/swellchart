import { Input } from '@/components/ui/input'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@/components/ui/input-group'
import { cn } from '@/lib/utils'
import type { ControlProps } from './types'
import { TOUCH_INPUT } from './types'

/** A number, a percentage or a list typed as text, with its unit after it. */
export function NumberInput({
  id,
  spec,
  value,
  onChange,
  disabled,
  invalid,
  describedBy,
}: ControlProps) {
  const unit = spec.kind === 'percent' || spec.kind === 'percentList' ? '%' : spec.unit
  const list = spec.kind === 'numberList' || spec.kind === 'percentList' || spec.kind === 'textList'
  return (
    <InputGroup className={TOUCH_INPUT} data-disabled={disabled}>
      <InputGroupInput
        id={id}
        type="text"
        inputMode={list ? 'text' : 'decimal'}
        autoComplete="off"
        value={String(value ?? '')}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        aria-invalid={invalid || undefined}
        aria-describedby={describedBy}
        className={cn(!list && 'price text-right')}
        placeholder={spec.nullable ? 'Not set' : undefined}
      />
      {unit && <InputGroupAddon align="inline-end">{unit}</InputGroupAddon>}
    </InputGroup>
  )
}

/** Plain text, a date or a time of day. */
export function TextInput({
  id,
  spec,
  value,
  onChange,
  disabled,
  invalid,
  describedBy,
}: ControlProps) {
  const type = spec.kind === 'date' ? 'date' : spec.kind === 'time' ? 'time' : 'text'
  return (
    <Input
      id={id}
      type={type}
      autoComplete="off"
      value={String(value ?? '')}
      onChange={(e) => onChange(e.target.value)}
      disabled={disabled}
      aria-invalid={invalid || undefined}
      aria-describedby={describedBy}
      className={cn(TOUCH_INPUT, type !== 'text' && 'price w-40')}
    />
  )
}

export function ReadonlyValue({ spec, value }: Pick<ControlProps, 'spec' | 'value'>) {
  return <span className="text-sm font-medium">{spec.format?.(value) ?? String(value ?? '')}</span>
}
