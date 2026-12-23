import type { QueryClient } from '@tanstack/react-query'

import { GapDetails } from '@/features/gaps/GapDetails'
import { gapKeys, GapNotFoundError } from '@/features/gaps/api'
import type { Gap } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'
import { resetStores, withDelay } from '@/test/fixtures'
import { fixtureGap, gapPage, seedGapQueries } from '@/test/gapFixtures'
import { Providers } from '@/test/Providers'
import { seedError } from '@/test/seed'
import preview from '../../../.storybook/preview'

function Frame({
  gap,
  seed,
  instruments,
}: {
  gap?: Gap
  seed?: (c: QueryClient) => void
  instruments?: Instrument[]
}) {
  return (
    <Providers
      instruments={instruments}
      seed={(c) => {
        seedGapQueries(c)
        if (gap) c.setQueryData(gapKeys.list({ limit: 1 }), gapPage([gap]))
        seed?.(c)
      }}
    >
      <div className="w-80 border bg-card">
        <GapDetails id={String(gap?.id ?? 404)} />
      </div>
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Gaps/Details',
  component: GapDetails,
  beforeEach: resetStores,
})

export const CmeGap = meta.story({ render: () => <Frame gap={fixtureGap({ id: 1 })} /> })

export const DelayedMarket = meta.story({
  name: 'Delayed market',
  render: () => (
    <Frame gap={fixtureGap({ id: 1 })} instruments={withDelay(['BTC@cme-continuous'])} />
  ),
})

export const PartialFill = meta.story({
  render: () => (
    <Frame
      gap={fixtureGap({
        id: 2,
        status: 'partial',
        fill_pct: 0.62,
        max_excursion: 1_840,
        notes: 'Holiday close',
      })}
    />
  ),
})

export const Filled = meta.story({
  render: () => (
    <Frame
      gap={fixtureGap({
        id: 3,
        status: 'filled',
        fill_pct: 1,
        filled_at: '2026-12-18T10:00:00Z',
        time_to_fill_seconds: 3.4 * 86_400,
        distance_pct: null,
      })}
    />
  ),
})

export const Fvg = meta.story({
  render: () => (
    <Frame
      gap={fixtureGap({
        id: 4,
        kind: 'fvg',
        tier: 'minor',
        tf: '1h',
        instrument: 'BTCUSDT@binance-spot',
        spot_equivalent: null,
        contract_symbol: null,
        basis_at_formation: null,
        zone_low: 96_900,
        zone_high: 97_300,
        fill_target: 96_900,
      })}
    />
  ),
})

export const Untracked = meta.story({
  render: () => <Frame gap={fixtureGap({ id: 5, tracked: false, distance_pct: null })} />,
})

export const NotFound = meta.story({
  render: () => (
    <Frame seed={(c) => seedError(c, gapKeys.one('404'), new GapNotFoundError('404'))} />
  ),
})
