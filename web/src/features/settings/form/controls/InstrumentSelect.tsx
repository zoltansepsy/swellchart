import { instrumentName } from '@/features/instruments/instruments'
import { useAllInstruments } from '../../queries'
import { SelectInput } from './choices'
import type { ControlProps } from './types'

/** One of the instruments, watched or not. Shows the current key while the list loads. */
export function InstrumentSelect({
  id,
  spec,
  value,
  onChange,
  disabled,
  invalid,
  describedBy,
}: ControlProps) {
  const instruments = useAllInstruments()
  const current = String(value ?? '')
  const options = (instruments.data ?? [])
    .filter((i) => i.watched || (!spec.watchedOnly && i.kind !== 'future'))
    .map((i) => ({ value: i.key, label: instrumentName(i) }))
  if (current !== '' && !options.some((o) => o.value === current))
    options.unshift({ value: current, label: current })
  return (
    <SelectInput
      id={id}
      label={spec.label}
      options={options}
      value={current}
      onChange={onChange}
      disabled={disabled || instruments.data === undefined}
      invalid={invalid}
      describedBy={describedBy}
    />
  )
}
