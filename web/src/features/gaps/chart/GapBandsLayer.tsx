import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'

import {
  useChart,
  usePriceTags,
  useReadoutSlot,
  useSeriesPrimitive,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import { MAX_LOADED_BARS, TF_SECONDS } from '@/features/chart/candles'
import type { PriceTag } from '@/features/chart/overlays/types'
import { selectGap } from '@/features/gaps/api'
import { GapBandPrimitive, type BandLook } from '@/features/gaps/chart/GapBandPrimitive'
import { GapHoverCard } from '@/features/gaps/chart/GapHoverCard'
import { nearestOpen, type Band } from '@/features/gaps/chart/model'
import { revealBand } from '@/features/gaps/chart/reveal'
import { useGapNotice } from '@/features/gaps/notice'
import type { Gap } from '@/lib/gaps'
import type { Time } from 'lightweight-charts'
import { useUi } from '@/stores/ui'

const NO_TAGS: PriceTag[] = []

interface Props {
  owner: 'gaps' | 'fvgs'
  look: BandLook
  bands: readonly Band[]
  /** For click, hover and selection. */
  gaps: ReadonlyMap<number, Gap>
  /** The CME layer: price tag and the 'gap' readout slot. */
  primary: boolean
  summary: string | null
}

/** Draws one set of bands on the chart and wires selection, click, hover and the tag. */
export function GapBandsLayer({ owner, look, bands, gaps, primary, summary }: Props) {
  const { chart, candles, store, controller, timeframe } = useChart()
  const client = useQueryClient()
  const primitive = useSeriesPrimitive(
    useMemo(
      () => new GapBandPrimitive(look, (t) => controller.timeToLogical(t)),
      [look, controller],
    ),
  )

  useEffect(() => primitive.setBands(bands), [primitive, bands])

  const selection = useUi((s) => s.selection)
  const selectedId =
    selection?.kind === 'gap'
      ? (bands.find((b) => String(b.gapId) === selection.id)?.id ?? null)
      : null
  useEffect(() => primitive.setSelected(selectedId), [primitive, selectedId])

  // Reveal: scroll to the selected band once per selection. An older one waits for older pages,
  // one page at a time, until the band is in or no page can bring it in: then the view goes back
  // to where it was and a status line says so.
  const revealedFor = useRef<unknown>(null)
  // The view before this selection's reveal jumped to the oldest bar; one per selection.
  const origin = useRef<{
    selection: unknown
    range: { from: Time; to: Time } | null
    jumped: boolean
  } | null>(null)
  useEffect(() => {
    if (selectedId === null) {
      revealedFor.current = null
      origin.current = null
      return
    }
    const band = bands.find((b) => b.id === selectedId)
    if (!band) return
    const attempt = () => {
      const state = store.getState()
      if (revealedFor.current === selection || !state.ready) return
      if (origin.current?.selection !== selection) {
        origin.current = { selection, range: chart.timeScale().getVisibleRange(), jumped: false }
      }
      const newest = state.latest?.bar.time
      const reachable =
        newest === undefined || band.from >= newest - MAX_LOADED_BARS * TF_SECONDS[timeframe]
      const result = revealBand(chart, candles, band, reachable && controller.canLoadOlder)
      if (result === 'older') {
        origin.current.jumped = true
        return
      }
      revealedFor.current = selection
      if (result === 'unreachable') {
        // Back to where the user was, but only if the reveal moved the view.
        if (origin.current.jumped && origin.current.range) {
          chart.timeScale().setVisibleRange(origin.current.range)
        }
        useGapNotice.getState().set('This gap formed before the loaded history.')
      }
      origin.current = null
    }
    attempt()
    return store.subscribe((state, prev) => {
      if (state.stats?.firstTime !== prev.stats?.firstTime || state.ready !== prev.ready) attempt()
    })
  }, [chart, candles, store, controller, timeframe, selection, selectedId, bands])

  // Click selects.
  useEffect(() => {
    const prefix = owner === 'gaps' ? 'gap:' : 'fvg:'
    const onClick = (param: Parameters<Parameters<typeof chart.subscribeClick>[0]>[0]) => {
      // A touch tap may arrive without hover info: fall back to what the pointer was last over.
      const id =
        param.hoveredInfo?.objectId ?? param.hoveredObjectId ?? store.getState().hovered?.id
      if (typeof id !== 'string' || !id.startsWith(prefix)) return
      const band = bands.find((b) => b.id === id)
      const gap = band ? gaps.get(band.gapId) : undefined
      if (gap) selectGap(client, gap)
    }
    chart.subscribeClick(onClick)
    return () => chart.unsubscribeClick(onClick)
  }, [chart, client, store, owner, bands, gaps])

  // The nearest open gap's price tag changes only when that gap changes, not on every tick.
  const [tags, setTags] = useState<PriceTag[]>(NO_TAGS)
  useEffect(() => {
    if (!primary) return
    const update = () => {
      const price = store.getState().latest?.bar.close
      const near = price === undefined ? null : nearestOpen(bands, price)
      setTags((cur) => {
        if (!near) return cur.length === 0 ? cur : NO_TAGS
        const label = near.approximate ? 'Gap ≈' : 'Gap'
        if (
          cur[0]?.id === 'gap-nearest' &&
          cur[0].price === near.target &&
          cur[0].label === label
        ) {
          return cur
        }
        return [{ id: 'gap-nearest', price: near.target, tone: 'gap-cme', label, priority: 30 }]
      })
    }
    update()
    return store.subscribe((state, prev) => {
      if (state.latest?.bar.close !== prev.latest?.bar.close) update()
    })
  }, [primary, bands, store])
  usePriceTags('gaps', primary ? tags : NO_TAGS)

  useReadoutSlot('gap', (ref) => {
    if (!primary) return null
    const b = nearestOpen(bands, ref)
    return b ? { price: b.target, label: b.approximate ? 'Gap ≈' : 'Gap' } : null
  })

  useSummaryLine(owner, summary)

  return <GapHoverCard owner={owner} bands={bands} gaps={gaps} />
}
