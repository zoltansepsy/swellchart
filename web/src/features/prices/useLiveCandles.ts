import { useEffect, useMemo, useRef, useState } from 'react'

import { openKlineStream, type StreamStatus } from '@/features/prices/klineSocket'
import { createLiveTailStore, type LiveTailStore } from '@/features/prices/liveTail'
import { noteStreamed } from '@/features/prices/lastStreamed'
import { liveSourceFor } from '@/features/prices/sources'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'

export type LiveStatus = StreamStatus | 'unavailable'

interface Options {
  onResume?: () => void
  /** Injected in tests. */
  open?: typeof openKlineStream
}

/**
 * The live candle stream for an instrument and timeframe: the forming bars go into `store`, which
 * the chart reads without re-rendering React. `status` is 'unavailable' for markets without a stream.
 */
export function useLiveCandles(
  instrument: Instrument | undefined,
  tf: Timeframe,
  { onResume, open = openKlineStream }: Options = {},
): { store: LiveTailStore; status: LiveStatus } {
  const key = instrument ? `${instrument.key}|${tf}` : ''
  const source = instrument ? liveSourceFor(instrument) : null
  const symbol = instrument?.symbol
  const instrumentKey = instrument?.key
  // eslint-disable-next-line react-hooks/exhaustive-deps -- one store per instrument and timeframe
  const store = useMemo(() => createLiveTailStore(), [key])
  const resume = useRef(onResume)
  useEffect(() => {
    resume.current = onResume
  })
  const [reported, setReported] = useState<{ key: string; status: StreamStatus }>({
    key: '',
    status: 'connecting',
  })

  useEffect(() => {
    if (!source || !symbol) return
    return open({
      url: source.url(symbol, tf),
      parse: (data) => source.parse(data, tf, symbol),
      subscribe: source.subscribe?.(symbol, tf),
      heartbeat: source.heartbeat,
      onKline: (k) => {
        noteStreamed(instrumentKey!)
        store.dispatch({ type: 'kline', bar: k.bar })
      },
      onStatus: (status) => setReported({ key, status }),
      onResume: () => resume.current?.(),
    })
  }, [source, symbol, instrumentKey, tf, key, store, open])

  if (!source) return { store, status: 'unavailable' }
  return { store, status: reported.key === key ? reported.status : 'connecting' }
}
