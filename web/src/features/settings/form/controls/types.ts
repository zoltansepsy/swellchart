import type { FieldSpec } from '../fields'

/** What every control gets from `FieldControl`. */
export interface ControlProps {
  id: string
  spec: FieldSpec
  /** The raw value (see `toRaw`). */
  value: unknown
  onChange: (value: unknown) => void
  disabled?: boolean
  invalid?: boolean
  describedBy?: string
}

export const TOUCH_INPUT = 'h-10 md:h-8'
