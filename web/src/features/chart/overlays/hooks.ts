import type { IPanePrimitive, ISeriesPrimitive } from 'lightweight-charts'
import { useContext, useEffect, useId, useRef, useSyncExternalStore } from 'react'

import type { Registry } from '@/features/chart/overlays/registry'

import type { ChartColors } from '@/features/chart/colors'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import type { PriceTag, ReadoutProvider, ReadoutSlot } from '@/features/chart/overlays/types'

export function useChart(): ChartContextValue {
  const value = useContext(ChartContext)
  if (!value) throw new Error('useChart must be used inside a chart')
  return value
}

interface Colorable {
  applyColors?(colors: ChartColors): void
}

/**
 * Attaches a primitive to the candle series while mounted. Create it once with `useMemo`; it
 * receives colour changes through its optional `applyColors`.
 */
export function useSeriesPrimitive<T extends ISeriesPrimitive & Colorable>(primitive: T): T {
  const { candles, colors } = useChart()
  useEffect(() => {
    candles.attachPrimitive(primitive)
    return () => candles.detachPrimitive(primitive)
  }, [candles, primitive])
  useEffect(() => primitive.applyColors?.(colors), [primitive, colors])
  return primitive
}

/** The same, for a pane (0 is the price pane). */
export function usePanePrimitive<T extends IPanePrimitive & Colorable>(
  paneIndex: number,
  primitive: T,
): T {
  const { chart, colors } = useChart()
  useEffect(() => {
    const pane = chart.panes()[paneIndex]
    if (!pane) return
    pane.attachPrimitive(primitive)
    return () => pane.detachPrimitive(primitive)
  }, [chart, paneIndex, primitive])
  useEffect(() => primitive.applyColors?.(colors), [primitive, colors])
  return primitive
}

/**
 * Fills a distance slot of the crosshair readout while mounted. Several overlays may fill the
 * same slot (a CME-gap and an FVG overlay both give 'gap'); the readout shows the nearest level. The provider is read through a
 * ref, so passing an inline function does not re-register on every render.
 */
export function useReadoutSlot(slot: ReadoutSlot, provider: ReadoutProvider) {
  const { readoutSlots } = useChart()
  // Each caller is its own owner: unmounting removes only its own provider.
  const owner = useId()
  const ref = useRef(provider)
  useEffect(() => {
    ref.current = provider
  })
  useEffect(() => {
    const key = `${slot}:${owner}`
    readoutSlots.set(key, { slot, provider: (price) => ref.current(price) })
    return () => readoutSlots.delete(key)
  }, [readoutSlots, slot, owner])
}

/** Shows price-scale tags while mounted; `owner` names the overlay. */
export function usePriceTags(owner: string, tags: readonly PriceTag[]) {
  const { tags: layer } = useChart()
  useEffect(() => {
    layer.set(owner, tags)
    return () => layer.clear(owner)
  }, [layer, owner, tags])
}

/** Adds a sentence to the screen-reader summary while mounted (null: none). */
export function useSummaryLine(key: string, text: string | null) {
  const { summaryLines } = useChart()
  useEffect(() => {
    if (text === null) return
    summaryLines.set(key, text)
    return () => summaryLines.delete(key)
  }, [summaryLines, key, text])
}

/** A registry's current entries; re-renders when they change. */
export function useRegistry<K, V>(registry: Registry<K, V>): ReadonlyMap<K, V> {
  return useSyncExternalStore(registry.subscribe, registry.getSnapshot)
}
