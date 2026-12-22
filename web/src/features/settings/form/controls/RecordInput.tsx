import { Input } from '@/components/ui/input'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@/components/ui/input-group'
import { SegmentedInput } from './choices'
import type { ControlProps } from './types'
import { TOUCH_INPUT } from './types'

const TRIPLE = ['Coarse', 'Medium', 'Fine']

/**
 * The values of a dictionary setting, one row per existing key. Keys are never added or removed:
 * a change is merged into the stored dictionary key by key, so a key could not be removed anyway.
 */
export function RecordInput({
  id,
  spec,
  value,
  onChange,
  disabled,
  invalid,
  describedBy,
}: ControlProps) {
  const record = (value ?? {}) as Record<string, unknown>
  const rs = spec.record!
  const set = (key: string, next: unknown) => onChange({ ...record, [key]: next })
  const keys = Object.keys(record)
  return (
    <div
      id={id}
      role="group"
      aria-label={spec.label}
      aria-describedby={describedBy}
      className="flex flex-col gap-2"
    >
      {rs.item === 'triple' && (
        <div className="grid grid-cols-[3rem_repeat(3,minmax(0,1fr))] gap-2 text-xs text-muted-foreground">
          <span />
          {TRIPLE.map((t) => (
            <span key={t}>{t}</span>
          ))}
        </div>
      )}
      {keys.map((key) => {
        const label = `${spec.label}, ${key}`
        const item = record[key]
        switch (rs.item) {
          case 'triple': {
            const parts = Array.isArray(item) ? (item as string[]) : ['', '', '']
            return (
              <div
                key={key}
                className="grid grid-cols-[3rem_repeat(3,minmax(0,1fr))] items-center gap-2"
              >
                <span className="price text-sm">{key}</span>
                {TRIPLE.map((t, i) => (
                  <Input
                    key={t}
                    aria-label={`${label}, ${t.toLowerCase()}`}
                    value={parts[i] ?? ''}
                    onChange={(e) =>
                      set(
                        key,
                        parts.map((p, n) => (n === i ? e.target.value : p)),
                      )
                    }
                    disabled={disabled}
                    aria-invalid={invalid || undefined}
                    className={`${TOUCH_INPUT} price min-w-0 px-1.5`}
                  />
                ))}
              </div>
            )
          }
          case 'select':
            return (
              <div key={key} className="flex items-center justify-between gap-3">
                <span className="text-sm">{key}</span>
                <SegmentedInput
                  options={rs.options ?? []}
                  value={String(item)}
                  onChange={(next) => set(key, next)}
                  disabled={disabled}
                  label={label}
                />
              </div>
            )
          case 'integer':
            return (
              <div key={key} className="flex items-center justify-between gap-3">
                <span className="price text-sm">{key}</span>
                <InputGroup className={`${TOUCH_INPUT} w-40`}>
                  <InputGroupInput
                    aria-label={label}
                    inputMode="numeric"
                    value={String(item ?? '')}
                    onChange={(e) => set(key, e.target.value)}
                    disabled={disabled}
                    aria-invalid={invalid || undefined}
                    className="price text-right"
                  />
                  {spec.unit && <InputGroupAddon align="inline-end">{spec.unit}</InputGroupAddon>}
                </InputGroup>
              </div>
            )
          case 'textList':
            return (
              <div key={key} className="flex flex-col gap-1">
                <span className="price text-xs text-muted-foreground break-all">{key}</span>
                <Input
                  aria-label={label}
                  value={String(item ?? '')}
                  onChange={(e) => set(key, e.target.value)}
                  disabled={disabled}
                  aria-invalid={invalid || undefined}
                  className={`${TOUCH_INPUT} price`}
                />
              </div>
            )
        }
      })}
    </div>
  )
}
