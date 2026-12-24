import { afterEach, describe, expect, it, vi } from 'vitest'

import { fetchMatches, postMatch } from '@/lib/matches'
import { fakeApi } from '@/test/fakeApi'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

afterEach(() => vi.unstubAllGlobals())

const answer = { plan: null, left: null }

describe('matches api', () => {
  it('reads the matches', async () => {
    const calls = fakeApi({
      'GET /matches': [200, { matches: [], none: [], complete_to: null, stale: false }],
    })
    await expect(fetchMatches()).resolves.toMatchObject({ matches: [] })
    expect(calls).toHaveLength(1)
  })

  it.each([
    [
      'a plan',
      {
        plan_id: 17,
        fills: ['a'],
        exit_fills: [],
        fill_price: 95_010,
        exit_price: null,
        notes: null,
      },
    ],
    ['none of my plans', { plan_id: null, fills: ['a', 'b'] }],
  ] as const)('sends the match for %s', async (_, body) => {
    const calls = fakeApi({ 'POST /matches': [200, answer] })
    await postMatch({ ...body, fills: [...body.fills] } as Parameters<typeof postMatch>[0])
    expect(calls[0]!.body).toEqual(body)
  })
})
