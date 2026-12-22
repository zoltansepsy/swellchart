import { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { copilotKeys } from '@/features/copilot/panel/api'
import {
  ANSWER_TIMEOUT_MS,
  GIVE_UP_MS,
  recoverTurn,
  sendTurn,
  SERVER_ERROR_TRIES,
} from '@/features/copilot/panel/turns'
import type { Conversation, ConversationDetail } from '@/lib/copilot'
import {
  chatOut,
  fixtureConversation,
  fixtureMessage,
  fixtureReply,
  fixtureUsage,
  seedCopilot,
} from '@/test/copilotFixtures'
import { fakeApi, type FakeResponse } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { useCopilot } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

const QUESTION = 'Why does the bullish daily count rank first?'
let client: QueryClient

beforeEach(() => {
  resetStores()
  vi.useFakeTimers({ now: new Date('2026-12-21T14:58:00Z'), shouldAdvanceTime: true })
  client = new QueryClient()
  useUi.setState({ instrument: 'BTCUSDT@binance-spot', timeframe: '4h' })
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const state = () => useCopilot.getState()
const send = (chat = 'new-1', message = QUESTION) =>
  sendTurn(client, { chat, message, topic: null })
const messages = (id: number) =>
  client
    .getQueryData<{ pages: ConversationDetail[] }>(copilotKeys.conversation(id))
    ?.pages.flatMap((p) => p.messages.map((m) => m.id))
const never = () => new Promise<FakeResponse>(() => {})
const detail = (over: Partial<ConversationDetail> = {}): ConversationDetail => ({
  conversation: fixtureConversation(),
  messages: [fixtureMessage(), fixtureReply()],
  has_more: false,
  ...over,
})

describe('sendTurn', () => {
  it('sends the chart shown at that moment and the topic without its title', async () => {
    const calls = fakeApi({ 'POST /copilot/chat': [200, chatOut()] })
    await sendTurn(client, {
      chat: 'new-1',
      message: `  ${QUESTION}  `,
      topic: { kind: 'gap', id: '4512', title: 'CME gap' },
    })
    expect(calls[0]!.body).toEqual({
      message: QUESTION,
      topic: { kind: 'gap', id: '4512' },
      instrument: 'BTCUSDT@binance-spot',
      timeframe: '4h',
    })
  })

  it('leaves out an instrument the API would refuse, and names a stored conversation', async () => {
    useUi.setState({ instrument: 'bad key' })
    const calls = fakeApi({ 'POST /copilot/chat': [200, chatOut()] })
    await send('17')
    expect(calls[0]!.body).toEqual({ message: QUESTION, conversation_id: 17, timeframe: '4h' })
  })

  it('writes the answer to the cache and renames the new chat', async () => {
    seedCopilot(client, { conversations: [fixtureConversation({ id: 9, title: 'Older' })] })
    fakeApi({ 'POST /copilot/chat': [200, chatOut()] })
    await send()
    expect(state()).toMatchObject({ active: '17', turns: {}, unread: ['17'] })
    expect(messages(17)).toEqual([101, 102])
    expect(client.getQueryData<Conversation[]>(copilotKeys.list)!.map((c) => c.id)).toEqual([17, 9])
    expect(client.getQueryData(copilotKeys.usage)).toMatchObject({ remaining: 46 })
  })

  it('appends to a cached conversation without repeating ids, and marks it seen', async () => {
    seedCopilot(client, { messages: [fixtureMessage({ id: 90 }), fixtureMessage()] })
    useCopilot.getState().open('17')
    useUi.getState().setCopilotOpen(true)
    fakeApi({ 'POST /copilot/chat': [200, chatOut()] })
    await send('17')
    expect(messages(17)).toEqual([90, 101, 102])
    expect(state().unread).toEqual([])
  })

  it('takes one question at a time per chat, and two chats at once', async () => {
    const calls = fakeApi({ 'POST /copilot/chat': never })
    void send('17')
    void send('17', 'Again?')
    void send('new-1')
    await vi.waitFor(() => expect(calls).toHaveLength(2))
    expect(Object.keys(state().turns)).toEqual(['17', 'new-1'])
  })

  it('at the cap says so and sets the remaining count to 0', async () => {
    fakeApi({
      'POST /copilot/chat': [
        429,
        { detail: { code: 'daily_cap', limit: 50, resets_at: '2026-12-22T00:00:00Z' } },
      ],
    })
    await send()
    expect(state().turns['new-1']).toMatchObject({ state: 'failed', failure: { kind: 'cap' } })
    expect(client.getQueryData(copilotKeys.usage)).toMatchObject({ remaining: 0, limit: 50 })
  })

  it('after the time limit checks for the answer instead of failing', async () => {
    const calls = fakeApi({ 'POST /copilot/chat': never })
    const sent = send()
    await vi.advanceTimersByTimeAsync(ANSWER_TIMEOUT_MS + 1)
    await sent
    expect(state().turns['new-1']!.state).toBe('checking')
    expect(calls).toHaveLength(1)
  })

  it('keeps the higher count when an older turn finishes last', async () => {
    client.setQueryData(copilotKeys.usage, fixtureUsage({ used: 50, remaining: 0 }))
    fakeApi({ 'POST /copilot/chat': [200, chatOut()] })
    await send()
    expect(client.getQueryData(copilotKeys.usage)).toMatchObject({ used: 50, remaining: 0 })
  })

  it('takes a lower count of another day', async () => {
    client.setQueryData(
      copilotKeys.usage,
      fixtureUsage({ used: 50, remaining: 0, resets_at: '2026-12-21T00:00:00Z' }),
    )
    fakeApi({ 'POST /copilot/chat': [200, chatOut()] })
    await send()
    expect(client.getQueryData(copilotKeys.usage)).toMatchObject({ used: 4 })
  })

  it('a reset aborts the request and nothing is written', async () => {
    let answer: (r: FakeResponse) => void = () => {}
    fakeApi({ 'POST /copilot/chat': () => new Promise<FakeResponse>((r) => (answer = r)) })
    const fake = window.fetch
    let signal: AbortSignal | null | undefined
    vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) => {
      signal = init?.signal
      return fake(input, init)
    })
    const sent = send()
    await vi.advanceTimersByTimeAsync(10)
    expect(signal?.aborted).toBe(false)
    useCopilot.getState().reset()
    expect(signal?.aborted).toBe(true)
    answer([200, chatOut()])
    await sent
    expect(state().turns).toEqual({})
    expect(state().unread).toEqual([])
    expect(messages(17)).toBeUndefined()
  })
})

describe('recoverTurn', () => {
  async function lose(chat: string) {
    const calls = fakeApi({ 'POST /copilot/chat': [504, { detail: 'Gateway timeout' }] })
    await send(chat)
    expect(state().turns[chat]!.state).toBe('checking')
    return calls
  }

  it('finds the saved answer of a stored chat, past an older identical question', async () => {
    seedCopilot(client, {
      messages: [fixtureMessage({ id: 90 }), fixtureReply({ id: 91 })],
    })
    await lose('17')
    const calls = fakeApi({
      'GET /copilot/conversations/17?limit=20': [
        200,
        detail({
          messages: [
            fixtureMessage({ id: 90 }),
            fixtureReply({ id: 91 }),
            fixtureMessage(),
            fixtureReply(),
          ],
        }),
      ],
    })
    await recoverTurn(client, '17')
    expect(state().turns).toEqual({})
    expect(messages(17)).toEqual([90, 91, 101, 102])
    expect(calls.every((c) => c.method === 'GET')).toBe(true)
  })

  it('fails a deleted conversation as gone', async () => {
    seedCopilot(client, { messages: [fixtureMessage({ id: 90 })] })
    await lose('17')
    fakeApi({ 'GET /copilot/conversations/17?limit=20': [404, { detail: 'Not found' }] })
    await recoverTurn(client, '17')
    expect(state().turns['17']).toMatchObject({ state: 'failed', failure: { kind: 'gone' } })
  })

  it('keeps looking, then gives up 5.5 minutes after asking', async () => {
    seedCopilot(client, { messages: [fixtureMessage({ id: 90 })] })
    await lose('17')
    fakeApi({ 'GET /copilot/conversations/17?limit=20': [200, detail({ messages: [] })] })
    await recoverTurn(client, '17')
    expect(state().turns['17']!.state).toBe('checking')
    vi.setSystemTime(Date.now() + GIVE_UP_MS + 1)
    await recoverTurn(client, '17')
    expect(state().turns['17']).toMatchObject({ state: 'failed', failure: { kind: 'lost' } })
  })
})

describe('recoverTurn, telling one answer from another', () => {
  const ONE = { kind: 'gap' as const, id: '1', title: 'Gap 1' }
  const TWO = { kind: 'gap' as const, id: '2', title: 'Gap 2' }
  const asked = (id: number, over: Partial<ConversationDetail['messages'][0]> = {}) =>
    fixtureMessage({ id: id * 10, topic: { kind: 'gap', id: '2' }, ...over })
  const saved = (id: number, question = asked(id)): [number, unknown] => [
    200,
    detail({
      conversation: fixtureConversation({ id }),
      messages: [question, fixtureReply({ id: question.id + 1, content: `About ${id}` })],
    }),
  ]
  /** A new chat about gap 2 that lost contact, after conversation `newest` was there. */
  async function lose(newest: number | null = 9) {
    if (newest !== null)
      seedCopilot(client, { conversations: [fixtureConversation({ id: newest })] })
    fakeApi({ 'POST /copilot/chat': [504, { detail: 'Gateway timeout' }] })
    await sendTurn(client, { chat: 'new-1', message: QUESTION, topic: TWO })
  }
  /** The server's side: these conversations, each with its detail. */
  const server = (list: { id: number; created_at?: string; detail?: [number, unknown] }[]) =>
    fakeApi({
      'GET /copilot/conversations?limit=10': [
        200,
        {
          conversations: list.map(({ id, created_at }) =>
            fixtureConversation({ id, ...(created_at ? { created_at } : {}) }),
          ),
        },
      ],
      ...Object.fromEntries(
        list.map((c) => [`GET /copilot/conversations/${c.id}?limit=20`, c.detail ?? saved(c.id)]),
      ),
    })
  const giveUp = async (chat = 'new-1') => {
    vi.setSystemTime(Date.now() + GIVE_UP_MS + 1)
    await recoverTurn(client, chat)
    return state().turns[chat]?.failure
  }

  it('takes the saved answer', async () => {
    await lose()
    server([{ id: 17 }])
    await recoverTurn(client, 'new-1')
    expect(state().active).toBe('17')
    expect(messages(17)).toEqual([170, 171])
  })

  // Each of these is in the list without the answer this turn waits for.
  it.each([
    ['one that was there before asking', { id: 9 }],
    ['one from long before asking', { id: 17, created_at: '2026-12-21T10:00:00Z' }],
    ['another question', { id: 17, detail: saved(17, asked(17, { content: 'Why?' })) }],
    [
      'the same words about another gap',
      {
        id: 17,
        detail: saved(17, asked(17, { topic: { kind: ONE.kind, id: ONE.id } })),
      },
    ],
    [
      'the same words about a plan of that number',
      {
        id: 17,
        detail: saved(17, asked(17, { topic: { kind: 'plan', id: '2' } })),
      },
    ],
    ['the same words about nothing', { id: 17, detail: saved(17, asked(17, { topic: null })) }],
  ])('leaves %s alone', async (_, candidate) => {
    await lose()
    server([candidate])
    await recoverTurn(client, 'new-1')
    expect(state().turns['new-1']!.state).toBe('checking')
    expect((await giveUp())!.message).toBe('No answer was saved for this question.')
  })

  it('does not take the answer another turn already has', async () => {
    // Asked and answered, then asked again with a list cache that does not know it yet.
    fakeApi({
      'POST /copilot/chat': [
        200,
        chatOut({ user_message: asked(17), conversation: fixtureConversation({ id: 17 }) }),
      ],
    })
    await sendTurn(client, { chat: 'new-1', message: QUESTION, topic: TWO })
    useCopilot.getState().newChat()
    client.removeQueries({ queryKey: copilotKeys.list })
    const chat = state().active
    seedCopilot(client, { conversations: [] })
    fakeApi({ 'POST /copilot/chat': [504, { detail: 'Gateway timeout' }] })
    await sendTurn(client, { chat, message: QUESTION, topic: TWO })
    server([{ id: 17 }])
    await recoverTurn(client, chat)
    expect(state().turns[chat]!.state).toBe('checking')
  })

  it('does not choose between two that both match, as with two tabs', async () => {
    await lose()
    server([{ id: 18 }, { id: 17 }])
    await recoverTurn(client, 'new-1')
    expect(state().turns['new-1']!.state).toBe('checking')
    expect(await giveUp()).toMatchObject({ retry: false })
    expect(state().turns['new-1']!.failure!.message).toMatch(/More than one/)
  })

  it('never guesses when the conversations before asking were not known', async () => {
    await lose(null)
    const calls = server([{ id: 17 }])
    await recoverTurn(client, 'new-1')
    expect(state().turns['new-1']!.state).toBe('checking')
    expect((await giveUp())!.message).toMatch(/cannot tell/)
    expect(calls).toEqual([])
  })

  it('in a stored chat, leaves the answer about another gap alone', async () => {
    seedCopilot(client, { messages: [fixtureMessage({ id: 90 })] })
    fakeApi({ 'POST /copilot/chat': [504, { detail: 'Gateway timeout' }] })
    await sendTurn(client, { chat: '17', message: QUESTION, topic: TWO })
    fakeApi({
      'GET /copilot/conversations/17?limit=20': saved(17, asked(17, { topic: ONE })),
    })
    await recoverTurn(client, '17')
    expect(state().turns['17']!.state).toBe('checking')
  })

  it.each([401, 403])('stops when the lookup is refused with %s', async (status) => {
    await lose()
    fakeApi({ 'GET /copilot/conversations?limit=10': [status, { detail: 'Not signed in' }] })
    await recoverTurn(client, 'new-1')
    expect(state().turns['new-1']).toMatchObject({
      state: 'failed',
      message: QUESTION,
      failure: { kind: 'session', retry: true },
    })
  })

  it('stops after the API failed a few lookups in a row', async () => {
    await lose()
    fakeApi({ 'GET /copilot/conversations?limit=10': [500, { detail: 'Boom' }] })
    for (let i = 1; i < SERVER_ERROR_TRIES; i++) await recoverTurn(client, 'new-1')
    server([])
    await recoverTurn(client, 'new-1')
    // A lookup that worked starts the count again.
    fakeApi({ 'GET /copilot/conversations?limit=10': [500, { detail: 'Boom' }] })
    for (let i = 1; i < SERVER_ERROR_TRIES; i++) await recoverTurn(client, 'new-1')
    expect(state().turns['new-1']!.state).toBe('checking')
    await recoverTurn(client, 'new-1')
    expect(state().turns['new-1']!.failure).toMatchObject({ kind: 'lost', retry: true })
  })

  it('keeps checking through network errors, but not for ever', async () => {
    await lose()
    fakeApi({})
    for (let i = 0; i <= SERVER_ERROR_TRIES; i++) await recoverTurn(client, 'new-1')
    expect(state().turns['new-1']!.state).toBe('checking')
    expect(await giveUp()).toMatchObject({ kind: 'lost', retry: true })
  })
})
