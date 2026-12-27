import { instrumentName, isBitcoin, useInstruments } from '@/features/instruments/instruments'
import { useAnalysisSettings } from '@/features/settings/queries'

export interface WaveSupport {
  /** False when the settings say the engine does not run on `instrument`; null when unknown. */
  supported: boolean | null
  /** A market of another coin without counts: they are Bitcoin's only. Known without settings. */
  bitcoinOnly: boolean
  /** The instruments it does run on, as `{ key, name }` (the watched ones). */
  runsOn: { key: string; name: string }[]
}

/** Which instruments have wave counts: `waves.instruments` of the analysis settings (#50). */
export function useWaveSupport(instrument: string | null): WaveSupport {
  const settings = useAnalysisSettings()
  const instruments = useInstruments()
  const keys = settings.data?.waves.instruments
  const bitcoinOnly = instrument !== null && !isBitcoin(instrument) && !keys?.includes(instrument)
  if (!keys || instrument === null) return { supported: null, bitcoinOnly, runsOn: [] }
  const runsOn = keys.map((key) => {
    const known = instruments.data?.find((i) => i.key === key)
    return { key, name: known ? instrumentName(known) : key }
  })
  return { supported: keys.includes(instrument), bitcoinOnly, runsOn }
}
