import { useLayout } from '@/app/layout'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'

import { currentBarSpacing } from '@/features/chart/barSpacing'
import { CLICK_ORDER, nearest, useClickTarget, type TouchHit } from '@/features/chart/clickTarget'
import {
  useChart,
  useReadoutSlot,
  useSeriesPrimitive,
  useSpots,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import { useMarks, type MarkSource } from '@/features/chart/overlays/marks'
import { MAX_LOADED_BARS, TF_SECONDS } from '@/features/chart/candles'
import { selectGap } from '@/features/gaps/api'
import { GapBandPrimitive, type BandLook } from '@/features/gaps/chart/GapBandPrimitive'
import { describeBand, nearestEachSide, nearestOpen, type Band } from '@/features/gaps/chart/model'
import { revealBand } from '@/features/gaps/chart/reveal'
import { gapSpots } from '@/features/gaps/chart/spots'
import { useGapNotice } from '@/features/gaps/notice'
import { useInstruments } from '@/features/instruments/instruments'
import type { Gap } from '@/lib/gaps'
import type { Logical, Time } from 'lightweight-charts'
import { useUi } from '@/stores/ui'

interface Props {
  owner: 'gaps' | 'fvgs'
  look: BandLook
  bands: readonly Band[]
  /** For click, hover and selection. */
  gaps: ReadonlyMap<number, Gap>
  /** The CME layer: the 'gap' readout slot. */
  primary: boolean
  summary: string | null
}

/** Draws one set of bands on the chart, names them and wires selection, click and card. */
export function GapBandsLayer({ owner, look, bands, gaps, primary, summary }: Props) {
  const { chart, candles, store, controller, timeframe, decimals } = useChart()
  const instruments = useInstruments().data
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
  useClickTarget({
    order: CLICK_ORDER[owner],
    touchHit: (x, y, reach) =>
      nearest([
        controller.labels.hitTest(x, y, owner, reach),
        primitive.hitTest(x, y, reach) as TouchHit | null,
      ]),
    onClick: (id) => {
      if (!id?.startsWith(owner === 'gaps' ? 'gap:' : 'fvg:')) return
      const band = bands.find((b) => b.id === id)
      const gap = band ? gaps.get(band.gapId) : undefined
      if (gap) selectGap(client, gap)
    },
  })

  // The nearest open gap above the price and the one below are named first: the order changes with
  // them, not on every tick. The ids as one text, so that the same two are no change.
  const [near, setNear] = useState('')
  useEffect(() => {
    const update = () => {
      const price = store.getState().latest?.bar.close
      setNear(
        price === undefined
          ? ''
          : nearestEachSide(bands, price)
              .map((b) => b.id)
              .join(' '),
      )
    }
    update()
    return store.subscribe((state, prev) => {
      if (state.latest?.bar.close !== prev.latest?.bar.close) update()
    })
  }, [bands, store])

  const phone = useLayout().mode === 'phone'
  const spots = useMemo(
    () =>
      gapSpots(
        bands,
        {
          tone: look.tone,
          minSpacing: look.labelMinBarSpacing,
          selected: selectedId,
          price: store.getState().latest?.bar.close ?? null,
          first: near ? near.split(' ') : [],
          phone,
        },
        {
          x: (time) => {
            const logical = controller.timeToLogical(time)
            return logical === null ? null : controller.logicalToX(logical as Logical)
          },
          y: (price) => candles.priceToCoordinate(price),
          spacing: () => currentBarSpacing(chart),
          newest: () => {
            const time = store.getState().latest?.bar.time
            const logical = time === undefined ? null : controller.timeToLogical(time)
            return logical === null ? null : controller.logicalToX(logical as Logical)
          },
          size: () => chart.paneSize(0),
        },
      ),
    [bands, look, selectedId, near, controller, candles, chart, store, phone],
  )
  useSpots(owner, spots)

  const source = useMemo<MarkSource>(
    () => ({
      group: 'Gaps',
      opens: () => true,
      card: (id) => {
        const band = bands.find((b) => b.id === id)
        const gap = band && gaps.get(band.gapId)
        if (!band || !gap) return null
        const price = store.getState().latest?.bar.close ?? null
        const [name, ...lines] = describeBand(band, gap, price, decimals, instruments ?? [])
        return { name: name!, term: owner === 'gaps' ? 'cme-gap' : 'fair-value-gap', lines }
      },
      list: () => bands.map((b) => ({ id: b.id, price: b.target, approximate: b.approximate })),
      select: (id) => {
        const band = bands.find((b) => b.id === id)
        const gap = band && gaps.get(band.gapId)
        if (gap) selectGap(client, gap)
      },
    }),
    [bands, gaps, owner, store, decimals, instruments, client],
  )
  useMarks(owner, source)

  useReadoutSlot('gap', (ref) => {
    if (!primary) return null
    const b = nearestOpen(bands, ref)
    return b ? { price: b.target, label: b.approximate ? 'Gap ≈' : 'Gap' } : null
  })

  useSummaryLine(owner, summary)

  return null
}
