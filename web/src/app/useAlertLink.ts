import { useEffect } from 'react'
import { useSearchParams } from 'react-router'

import { useLayout } from '@/app/layout'
import { pickInstrument, useInstruments } from '@/features/instruments/instruments'
import { useStableCallback } from '@/hooks/useStableCallback'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'

/**
 * What an alert link names (`/plans?plan=<id>`, `/gaps?gap=<id>`, …), opened once. It waits for
 * the instrument to settle, because picking one clears the selection, and for `ready` (the named
 * thing looked up), and tells the store the layout first: on a first load this runs before the
 * shell has. `open` gets the watched instruments, none when they cannot be loaded.
 */
export function useAlertLink(
  name: string,
  open: (value: string, instruments: readonly Instrument[]) => void,
  ready = true,
) {
  const [params, setParams] = useSearchParams()
  const value = params.get(name)
  const { mode } = useLayout()
  const instruments = useInstruments()
  const instrument = useUi((s) => s.instrument)
  const settled = instruments.data
    ? pickInstrument(instrument, instruments.data) === instrument
    : instruments.isError
  const openNow = useStableCallback((found: string) => open(found, instruments.data ?? []))
  useEffect(() => {
    if (value === null || !settled || !ready) return
    useUi.getState().setLayoutMode(mode)
    if (value !== '') openNow(value)
    setParams(
      (next) => {
        next.delete(name)
        return next
      },
      { replace: true },
    )
  }, [name, value, settled, ready, mode, openNow, setParams])
}
