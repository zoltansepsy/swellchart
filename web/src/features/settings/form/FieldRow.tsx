import { RotateCcw } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import { FieldControl } from './controls/FieldControl'
import { displayValue, fieldId, sameValue, type FieldSpec } from './fields'
import type { SettingsFormState } from './useSettingsForm'

/** One setting: label and help, its control, "Default: …" with a reset, and its error. */
export function FieldRow({ spec, form }: { spec: FieldSpec; form: SettingsFormState }) {
  const id = fieldId(spec.path)
  const helpId = `${id}-help`
  const errorId = `${id}-error`
  const hintId = `${id}-hint`
  const error = form.errors[spec.path]
  const disabled = spec.enabledWhen ? !spec.enabledWhen(form.get) : false
  const edited = form.dirtyPaths.includes(spec.path)
  const readonly = spec.kind === 'readonly'
  const inline = spec.kind === 'toggle'
  // Tables of inputs need the full width, so their label sits above them at every size.
  const wide =
    spec.kind === 'record' && spec.record?.item !== 'select' && spec.record?.item !== 'integer'
  const fallback = form.defaultValue(spec.path)
  const differs =
    !readonly && (error !== undefined || !sameValue(spec, form.get(spec.path), fallback))
  const defaultText = displayValue(spec, fallback)
  // With an error the form holds the server's value, not what is typed: a hint would be about that.
  const hint = error === undefined ? spec.hint?.(form.get) : null
  const describedBy = [spec.help ? helpId : null, hint ? hintId : null, error ? errorId : null]
    .filter(Boolean)
    .join(' ')

  const label = (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
      {edited && (
        <span className="size-1.5 rounded-full bg-primary" aria-hidden="true">
          <span className="sr-only">unsaved</span>
        </span>
      )}
      <span className="text-sm font-medium">{spec.label}</span>
      {edited && <span className="sr-only">(unsaved)</span>}
      {spec.calibrate && (
        <Tooltip>
          <TooltipTrigger asChild>
            <span tabIndex={0} className="rounded-md border px-1.5 text-xs text-muted-foreground">
              calibrate
            </span>
          </TooltipTrigger>
          <TooltipContent>
            {typeof spec.calibrate === 'string'
              ? spec.calibrate
              : 'Revisit after the first backtest'}
          </TooltipContent>
        </Tooltip>
      )}
    </span>
  )
  const help = spec.help && (
    <p id={helpId} className="text-xs text-muted-foreground">
      {spec.help}
    </p>
  )
  const footer = (
    <>
      {hint && (
        <p id={hintId} className="price text-xs text-muted-foreground">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} className="text-xs text-destructive">
          {error}
        </p>
      )}
      {differs && (
        <div className="flex items-center gap-1 text-xs text-muted-foreground">
          <span>Default: {defaultText}</span>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            aria-label={`Reset ${spec.label} to the default, ${defaultText}`}
            onClick={() => form.reset(spec.path)}
          >
            <RotateCcw />
          </Button>
        </div>
      )}
    </>
  )

  if (inline)
    return (
      <div className={cn('flex flex-col gap-1 px-4 py-3', disabled && 'opacity-60')}>
        <div className="flex min-h-10 items-center justify-between gap-4">
          <label htmlFor={id} className="flex min-w-0 flex-1 flex-col gap-0.5">
            {label}
            {help}
          </label>
          <FieldControl
            id={id}
            spec={spec}
            value={form.raw(spec.path)}
            onChange={(v) => form.set(spec.path, v)}
            disabled={disabled}
            invalid={error !== undefined}
            describedBy={describedBy || undefined}
          />
        </div>
        {footer}
      </div>
    )

  // One tree for every width: stacked on a phone (label, control, help), two columns from md.
  return (
    <div
      className={cn(
        wide
          ? 'flex flex-col gap-1.5 px-4 py-3'
          : 'flex flex-col gap-1.5 px-4 py-3 md:grid md:grid-cols-[1fr_15rem] md:grid-rows-[auto_1fr] md:gap-x-6 md:gap-y-0.5',
        disabled && 'opacity-60',
      )}
    >
      <div className="order-1 min-w-0 md:col-start-1 md:row-start-1">
        {readonly ? <span>{label}</span> : <label htmlFor={id}>{label}</label>}
      </div>
      <div
        className={cn(
          'flex min-w-0 flex-col gap-1.5 md:col-start-2 md:row-span-2 md:row-start-1',
          wide ? 'order-3 md:col-start-auto md:row-span-1 md:row-start-auto' : 'order-2',
        )}
      >
        <FieldControl
          id={id}
          spec={spec}
          value={readonly ? form.serverValue(spec.path) : form.raw(spec.path)}
          onChange={(v) => form.set(spec.path, v)}
          disabled={disabled}
          invalid={error !== undefined}
          describedBy={describedBy || undefined}
        />
        {footer}
      </div>
      {help && (
        <div className={cn(wide ? 'order-2' : 'order-3 md:col-start-1 md:row-start-2')}>{help}</div>
      )}
    </div>
  )
}
