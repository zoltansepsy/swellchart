import { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { copilotKeys } from '@/features/copilot/panel/api'
import {
  ANSWER_TIMEOUT_MS,
  GIVE_UP_MS,
  recoverTurn,
  sendTurn,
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

  it('a reset aborts the request and nothing is written', async () => {
    let answer: (r: FakeResponse) => void = () => {}
    fakeApi({ 'POST /copilot/chat': () => new Promise<FakeResponse>((r) => (answer = r)) })
    const sent = send()
    await vi.advanceTimersByTimeAsync(10)
    useCopilot.getState().reset()
    answer([200, chatOut()])
    await sent
    expect(state()).toMatchObject({ turns: {}, unread: [] })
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

  it('finds a new chat among the recent conversations, not an older one', async () => {
    seedCopilot(client, { conversations: [fixtureConversation({ id: 9 })] })
    await lose('new-1')
    const calls = fakeApi({
      'GET /copilot/conversations?limit=10': [
        200,
        {
          conversations: [
            fixtureConversation({ id: 17 }),
            fixtureConversation({ id: 16, created_at: '2026-12-21T10:00:00Z' }),
            fixtureConversation({ id: 9 }),
          ],
        },
      ],
      'GET /copilot/conversations/17?limit=20': [200, detail()],
    })
    await recoverTurn(client, 'new-1')
    expect(state()).toMatchObject({ active: '17', turns: {} })
    expect(calls).toHaveLength(2)
  })

  it('fails a deleted conversation as gone', async () => {
    await lose('17')
    fakeApi({ 'GET /copilot/conversations/17?limit=20': [404, { detail: 'Not found' }] })
    await recoverTurn(client, '17')
    expect(state().turns['17']).toMatchObject({ state: 'failed', failure: { kind: 'gone' } })
  })

  it('keeps looking, then gives up 5.5 minutes after asking', async () => {
    client.setQueryData(copilotKeys.usage, fixtureUsage())
    await lose('17')
    fakeApi({ 'GET /copilot/conversations/17?limit=20': [200, detail({ messages: [] })] })
    await recoverTurn(client, '17')
    expect(state().turns['17']!.state).toBe('checking')
    vi.setSystemTime(Date.now() + GIVE_UP_MS + 1)
    await recoverTurn(client, '17')
    expect(state().turns['17']).toMatchObject({ state: 'failed', failure: { kind: 'lost' } })
  })
})
