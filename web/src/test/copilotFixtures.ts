import type { QueryClient } from '@tanstack/react-query'

import type { ChatOut, Conversation, CopilotMessage, Usage } from '@/lib/copilot'
import { queryKeys } from '@/lib/queryKeys'

export const fixtureConversation = (over: Partial<Conversation> = {}): Conversation => ({
  id: 17,
  title: 'Why does the bullish daily count rank first?',
  created_at: '2026-12-21T14:58:00Z',
  updated_at: '2026-12-21T14:59:00Z',
  ...over,
})

export const fixtureMessage = (over: Partial<CopilotMessage> = {}): CopilotMessage => ({
  id: 101,
  role: 'user',
  content: 'Why does the bullish daily count rank first?',
  created_at: '2026-12-21T14:58:00Z',
  status: null,
  number_check: null,
  topic: null,
  tool_calls: [],
  citations: [],
  ...over,
})

// The answers below are shortened from real ones over test data.

export const REPLY_TEXT = `**The bullish daily count ranks first because it scores higher on the one factor the app shows.**

**Leading count, rank 1: bullish impulse, wave ③ in progress** [scenario btc-1d-000001]
- Score: 0.82. Relative likelihood: 62%.
- Wave ① went from 90,000 to 96,000. Wave ② pulled back to 93,000.
- Target zone: 102,300–102,900. It lines up with CME gap 4512.
  - Past 93,000 sits the fill target of another gap [gap 4520].

### Open CME gaps

| Gap | Side | CME zone | Distance |
|---|---|---|---|
| [Gap 4520] | Below | 91,400 – 91,800 | −3.94% |
| [gap 4512] | Above | 102,600 – 102,900 | +7.88% |

It appears on all four timeframes [scenario btc-1w-000001, btc-1d-000001, btc-4h-000001].`

export const fixtureReply = (over: Partial<CopilotMessage> = {}): CopilotMessage =>
  fixtureMessage({
    id: 102,
    role: 'assistant',
    content: REPLY_TEXT,
    created_at: '2026-12-21T14:59:00Z',
    status: 'answered',
    number_check: { status: 'passed', removed: [], note: null },
    ...over,
  })

export const strippedReply = fixtureReply({
  content:
    'The target zone is 102,300 to 102,900 [scenario btc-1d-000001]. The chance of reaching it is [removed].',
  number_check: {
    status: 'stripped',
    removed: ['71%'],
    note: 'Some numbers could not be matched to the app’s data and were removed.',
  },
})

export const refusedReply = fixtureReply({
  content: 'I can’t help with that. I can explain the wave counts, gaps, plans and sizing.',
  status: 'refused',
  number_check: { status: 'skipped', removed: [], note: null },
})

export const incompleteReply = fixtureReply({
  content: 'The leading count is an upward impulse [scenario btc-1d-000001], and the',
  status: 'incomplete',
  number_check: { status: 'passed', removed: [], note: null },
})

export const fixtureUsage = (over: Partial<Usage> = {}): Usage => ({
  used: 3,
  limit: 50,
  remaining: 47,
  resets_at: '2026-12-22T00:00:00Z',
  ...over,
})

export const chatOut = (over: Partial<ChatOut> = {}): ChatOut => ({
  conversation: fixtureConversation(),
  user_message: fixtureMessage(),
  reply: fixtureReply(),
  usage: fixtureUsage({ used: 4, remaining: 46 }),
  ...over,
})

/** Puts the copilot's server state in the cache, so a story or test fetches nothing. */
export function seedCopilot(
  client: QueryClient,
  {
    conversations = [fixtureConversation()],
    messages,
    usage = fixtureUsage(),
    hasMore = false,
  }: {
    conversations?: Conversation[]
    /** Of the first conversation. */
    messages?: CopilotMessage[]
    usage?: Usage
    hasMore?: boolean
  } = {},
) {
  client.setQueryData([...queryKeys.copilot, 'list'], conversations)
  client.setQueryData([...queryKeys.copilot, 'usage'], usage)
  const conversation = conversations[0]
  if (messages && conversation) {
    client.setQueryData([...queryKeys.copilot, 'conversation', conversation.id], {
      pages: [{ conversation, messages, has_more: hasMore }],
      pageParams: [null],
    })
  }
}
