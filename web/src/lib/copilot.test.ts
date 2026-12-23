import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  deleteConversation,
  fetchConversation,
  fetchConversations,
  fetchUsage,
  postChat,
  refLabel,
} from '@/lib/copilot'
import { chatOut, fixtureConversation, fixtureUsage } from '@/test/copilotFixtures'
import { fakeApi } from '@/test/fakeApi'

afterEach(() => vi.unstubAllGlobals())

describe('copilot API', () => {
  it('asks the paths the backend serves', async () => {
    const detail = { conversation: fixtureConversation(), messages: [], has_more: false }
    const calls = fakeApi({
      'POST /copilot/chat': [200, chatOut()],
      'GET /copilot/conversations?limit=200': [200, { conversations: [fixtureConversation()] }],
      'GET /copilot/conversations/17': [200, detail],
      'GET /copilot/conversations/17?limit=50&before=90': [200, detail],
      'GET /copilot/usage': [200, fixtureUsage()],
      'DELETE /copilot/conversations/17': [204],
    })
    await postChat({ message: 'Hi', topic: { kind: 'gap', id: '4512' }, timeframe: '1d' })
    await expect(fetchConversations()).resolves.toEqual([fixtureConversation()])
    await fetchConversation(17)
    await fetchConversation(17, { limit: 50, before: 90 })
    await fetchUsage()
    await expect(deleteConversation(17)).resolves.toBeUndefined()
    expect(calls[0]!.body).toEqual({
      message: 'Hi',
      topic: { kind: 'gap', id: '4512' },
      timeframe: '1d',
    })
    expect(calls).toHaveLength(6)
  })

  it('labels a citation briefly', () => {
    expect(refLabel({ kind: 'scenario', id: 'btcusdt-binance-spot-1d-000123' })).toBe('1d #123')
    expect(refLabel({ kind: 'scenario', id: 'btc-15m-000007' })).toBe('15m #7')
    expect(refLabel({ kind: 'gap', id: '4512' })).toBe('Gap 4512')
    expect(refLabel({ kind: 'plan', id: '17' })).toBe('Plan 17')
    expect(refLabel({ kind: 'scenario', id: 's1' })).toBe('s1')
  })
})
