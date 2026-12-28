import { useMemo } from 'react'
import { useStore } from 'zustand'

import { useChart, useLevels } from '@/features/chart/overlays/hooks'
import { useMarks, type MarkSource } from '@/features/chart/overlays/marks'
import { label } from '@/features/help/terms'
import { formatPrice } from '@/lib/format'
import { useUi } from '@/stores/ui'

const ID = 'price-now'

/** "Price now" as a level of the label layout: named, and in place of the library's price line. */
export function PriceLevel() {
  const { store, decimals } = useChart()
  const price = useStore(store, (s) => s.latest?.bar.close)
  // On a phone the price never goes behind "more labels".
  const phone = useUi((s) => s.layoutMode === 'phone')
  const rising = useStore(store, (s) => !s.latest || s.latest.bar.close >= s.latest.bar.open)
  const levels = useMemo(
    () =>
      price === undefined
        ? []
        : [
            {
              id: ID,
              kind: 'price' as const,
              price,
              text: label('price-now'),
              short: label('price-now'),
              tone: rising ? ('bull' as const) : ('bear' as const),
              ...(phone ? { rank: 0.5, keep: true } : { rank: 4 }),
              line: 'dotted' as const,
            },
          ],
    [price, rising, phone],
  )
  useLevels('price', levels)
  const source = useMemo<MarkSource | null>(
    () =>
      price === undefined
        ? null
        : {
            group: 'Other',
            card: (id) =>
              id === ID
                ? {
                    name: label('price-now'),
                    term: 'price-now',
                    lines: [`Level ${formatPrice(price, decimals)}`],
                  }
                : null,
            list: () => [{ id: ID, price }],
          },
    [price, decimals],
  )
  useMarks('price', source)
  return null
}
