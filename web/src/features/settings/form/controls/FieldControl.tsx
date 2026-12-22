import type { FieldSpec } from '../fields'
import { SegmentedInput, SelectInput, TimeframeSetInput, ToggleInput } from './choices'
import { InstrumentSelect } from './InstrumentSelect'
import { NumberInput, ReadonlyValue, TextInput } from './inputs'
import { RecordInput } from './RecordInput'
import { TimeRangeInput } from './TimeRangeInput'
import { TimeZonePicker } from './TimeZonePicker'
import type { ControlProps } from './types'

/** The control for a field's kind. */
export function FieldControl(props: ControlProps) {
  const { id, spec, value, onChange, disabled, invalid, describedBy } = props
  switch (spec.kind) {
    case 'number':
    case 'integer':
    case 'percent':
    case 'numberList':
    case 'percentList':
    case 'textList':
      return <NumberInput {...props} />
    case 'text':
    case 'date':
    case 'time':
      return <TextInput {...props} />
    case 'toggle':
      return <ToggleInput {...props} label={spec.label} />
    case 'select': {
      const options = spec.options ?? []
      return options.length <= 3 ? (
        <SegmentedInput
          id={id}
          options={options}
          value={String(value ?? '')}
          onChange={onChange}
          disabled={disabled}
          label={spec.label}
          describedBy={describedBy}
        />
      ) : (
        <SelectInput
          id={id}
          options={options}
          value={String(value ?? '')}
          onChange={onChange}
          disabled={disabled}
          invalid={invalid}
          describedBy={describedBy}
          label={spec.label}
        />
      )
    }
    case 'instrument':
      return <InstrumentSelect {...props} />
    case 'timeRange':
      return <TimeRangeInput {...props} />
    case 'timezone':
      return <TimeZonePicker {...props} />
    case 'timeframeSet':
      return <TimeframeSetInput {...props} />
    case 'record':
      return <RecordInput {...props} />
    case 'readonly':
      return <ReadonlyValue spec={spec as FieldSpec} value={value} />
  }
}
