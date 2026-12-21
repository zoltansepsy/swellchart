import { Check, ChevronsUpDown } from 'lucide-react'
import { useMemo, useState } from 'react'

import { Button } from '@/components/ui/button'
import {
  Command,
  CommandEmpty,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import type { ControlProps } from './types'
import { TOUCH_INPUT } from './types'

/** "UTC+01:00" for a zone right now ("GMT" is shown as "UTC"). */
export function zoneOffset(zone: string, at: Date = new Date()): string {
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: zone,
      timeZoneName: 'longOffset',
    }).formatToParts(at)
    const name = parts.find((p) => p.type === 'timeZoneName')?.value ?? 'GMT'
    return name.replace('GMT', 'UTC')
  } catch {
    return ''
  }
}

function listZones(): string[] {
  const supported = (Intl as { supportedValuesOf?: (key: string) => string[] }).supportedValuesOf
  if (!supported) return []
  return ['UTC', ...supported('timeZone').filter((z) => z !== 'UTC')]
}

const deviceZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone

/** The browser's IANA zones with their offsets. The API's own list decides what is valid. */
export function TimeZonePicker({
  id,
  value,
  onChange,
  disabled,
  invalid,
  describedBy,
}: ControlProps) {
  const [open, setOpen] = useState(false)
  const zone = String(value ?? '')
  const zones = useMemo(() => (open ? listZones() : []), [open])
  const offsets = useMemo(() => new Map(zones.map((z) => [z, zoneOffset(z)])), [zones])

  if (!(Intl as { supportedValuesOf?: unknown }).supportedValuesOf)
    return (
      <Input
        id={id}
        value={zone}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        className={TOUCH_INPUT}
        aria-describedby={describedBy}
      />
    )

  const choose = (next: string) => {
    onChange(next)
    setOpen(false)
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          id={id}
          type="button"
          variant="outline"
          role="combobox"
          aria-expanded={open}
          disabled={disabled}
          aria-invalid={invalid || undefined}
          aria-describedby={describedBy}
          className="h-10 w-full justify-between font-normal md:h-8"
        >
          <span className="truncate">
            {zone} <span className="text-muted-foreground">· {zoneOffset(zone)}</span>
          </span>
          <ChevronsUpDown className="opacity-50" aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80 gap-1 p-1">
        <Command>
          <CommandInput placeholder="Search time zones" />
          <CommandList>
            <CommandEmpty>No time zone found.</CommandEmpty>
            {zones.map((z) => (
              <CommandItem key={z} value={z} onSelect={() => choose(z)}>
                <span className="truncate">{z}</span>
                <span className="ml-auto text-xs text-muted-foreground">{offsets.get(z)}</span>
                {z === zone && <Check aria-hidden />}
              </CommandItem>
            ))}
          </CommandList>
        </Command>
        <Button type="button" variant="ghost" size="sm" onClick={() => choose(deviceZone())}>
          Use this device&apos;s time zone ({deviceZone()})
        </Button>
      </PopoverContent>
    </Popover>
  )
}
