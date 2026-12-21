import { useEffect } from 'react'

import { pickInstrument, useInstruments } from '@/features/instruments/instruments'
import { useUi } from '@/stores/ui'

/** Picks the instrument once the watched ones are known (the saved one, else the default). */
export function useDefaultInstrument() {
  const { data } = useInstruments()
  const instrument = useUi((s) => s.instrument)
  const setInstrument = useUi((s) => s.setInstrument)
  useEffect(() => {
    if (!data) return
    const next = pickInstrument(instrument, data)
    if (next && next !== instrument) setInstrument(next)
  }, [data, instrument, setInstrument])
}
