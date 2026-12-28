/** Invented sudden moves for tests and stories, around the news fixtures' "now". */
import type { QueryClient } from '@tanstack/react-query'

import { movesKey } from '@/features/news/moves/api'
import type { MoveHeadline, PriceMove, PriceMoves } from '@/lib/moves'

const NOW = '2026-12-21T15:00:00Z'

export function moveHeadline(id: number, over: Partial<MoveHeadline> = {}): MoveHeadline {
  return {
    id,
    source: 'tree',
    name: 'Tree News',
    author: null,
    title: `Invented headline ${id}`,
    link: `https://example.com/${id}`,
    published_at: null,
    listed_at: '2026-12-21T14:00:00Z',
    live: true,
    edited_at: null,
    topic: 'other',
    at_detection: true,
    similar: 0,
    ...over,
  }
}

export function move(id: number, ended = '2026-12-21T14:02:00Z', over: Partial<PriceMove> = {}) {
  const end = Date.parse(ended)
  return {
    id,
    instrument: 'BTCUSDT@bybit-perp',
    direction: 'down',
    window_minutes: 5,
    started_at: new Date(end - 5 * 60_000).toISOString(),
    ended_at: ended,
    detected_at: new Date(end + 12_000).toISOString(),
    from_price: 111_700,
    to_price: 109_689.9,
    size: 0.018,
    usual_size: 0.002,
    threshold: 0.012,
    tree_connected: true,
    headlines: [],
    headlines_left_out: 0,
    ...over,
  } satisfies PriceMove
}

export const sampleMoves: PriceMove[] = [
  move(7, '2026-12-21T14:02:00Z', {
    headlines: [
      moveHeadline(1, {
        author: 'example_wire_with_a_long_handle',
        name: '@example_wire_with_a_long_handle',
        title: 'Invented: EXAMPLE BRIDGE DRAINED, TEAM ASKS USERS TO REVOKE APPROVALS',
        link: 'https://x.com/example/status/1',
        listed_at: '2026-12-21T14:03:00Z',
        similar: 2,
      }),
      moveHeadline(2, {
        author: 'example_reporter',
        name: '@example_reporter',
        title: `Invented long post. ${'The team of the example bridge says it paused the contracts. '.repeat(4)}`,
        link: 'https://x.com/example/status/2',
        listed_at: '2026-12-21T13:59:00Z',
      }),
      moveHeadline(3, {
        name: 'Example Exchange',
        title: 'Withdrawals on one network are delayed',
        listed_at: '2026-12-21T13:55:00Z',
      }),
    ],
  }),
  move(6, '2026-12-21T09:18:00Z', { size: 0.013, to_price: 114_555.5, tree_connected: false }),
  move(5, '2026-12-21T07:04:00Z', {
    direction: 'up',
    size: 0.021,
    window_minutes: 15,
    to_price: 114_632.5,
    tree_connected: null,
    headlines: [moveHeadline(4, { name: 'CoinDesk', source: 'coindesk' })],
  }),
  move(4, '2026-12-19T18:40:00Z', {
    direction: 'up',
    size: 0.014,
    to_price: 115_414.6,
    tree_connected: null,
  }),
]

export function movesPage(moves: PriceMove[] = sampleMoves, more = false): PriceMoves {
  return { as_of: NOW, moves, more }
}

export function seedMoves(client: QueryClient, page: PriceMoves = movesPage([])) {
  client.setQueryData(movesKey, { pages: [page], pageParams: [undefined] })
}
