import { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { copilotKeys } from '@/features/copilot/panel/api'
import {
  ANSWER_TIMEOUT_MS,
  FAILURE_TRIES,
  GIVE_UP_MS,
  recoverTurn,
  resendTurn,
  sendTurn,
} from '@/features/copilot/panel/turns'
import type { Conversation, ConversationDetail } from '@/lib/copilot'
import {
  chatOut,
  fixtureConversation,
  fixtureMessage,
  fixtureUsage,
  seedCopilot,
} from '@/test/copilotFixtures'
import { fakeApi, type FakeResponse } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { SETTLE_MS, useCopilot } from '@/stores/copilot'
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

describe('sendTurn', () => {
  it('sends the chart shown at that moment and the topic without its title', async () => {
    const calls = fakeApi({ 'POST /copilot/chat': [200, chatOut()] })
    await sendTurn(client, {
      chat: 'new-1',
      message: `  ${QUESTION}  `,
      topic: { kind: 'gap', id: '4512', title: 'CME gap' },
    })
    expect(calls[0]!.body).toEqual({
      key: expect.any(String),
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
    expect(calls[0]!.body).toEqual({
      key: expect.any(String),
      message: QUESTION,
      conversation_id: 17,
      timeframe: '4h',
    })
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

  it('has the conversation loaded again: the server may hold more than this tab saw', async () => {
    const key = copilotKeys.conversation(17)
    client.setQueryData(key, {
      pages: [{ conversation: fixtureConversation(), messages: [], has_more: false }],
      pageParams: [null],
    })
    fakeApi({ 'POST /copilot/chat': [200, chatOut()] })
    await send('17')
    expect(messages(17)).toEqual([101, 102])
    expect(client.getQueryState(key)!.isInvalidated).toBe(true)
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

  it('takes a count of the next day and not the one before it', async () => {
    const tomorrow = fixtureUsage({ used: 1, remaining: 49, resets_at: '2026-12-23T00:00:00Z' })
    client.setQueryData(copilotKeys.usage, tomorrow)
    fakeApi({ 'POST /copilot/chat': [200, chatOut()] })
    await send()
    expect(client.getQueryData(copilotKeys.usage)).toEqual(tomorrow)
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

describe('resendTurn', () => {
  it('sends the same question under the same key, about the chart it was asked on', async () => {
    const calls = fakeApi({ 'POST /copilot/chat': [502, { detail: 'The model service failed.' }] })
    await send('17')
    const failed = state().turns['17']!
    useUi.setState({ instrument: 'ES@cme-continuous', timeframe: '1h' })
    await resendTurn(client, '17', failed)
    expect(calls[1]!.body).toEqual(calls[0]!.body)
    expect(calls[0]!.body).toMatchObject({ key: failed.key, conversation_id: 17, timeframe: '4h' })
  })

  it('gives each new question its own key', async () => {
    const calls = fakeApi({ 'POST /copilot/chat': [502, { detail: 'The model service failed.' }] })
    await send('17')
    await send('17')
    const keys = calls.map((c) => (c.body as { key: string }).key)
    expect(new Set(keys).size).toBe(2)
  })

  it('goes on waiting when the first is still being answered', async () => {
    fakeApi({ 'POST /copilot/chat': [409, { detail: { code: 'answer_in_progress' } }] })
    await send('17')
    expect(state().turns['17']!.state).toBe('checking')
  })

  it('marks a question the server may have counted, and keeps the mark', async () => {
    fakeApi({ 'POST /copilot/chat': [502, { detail: 'The model service failed.' }] })
    await send('17')
    expect(state().turns['17']!.mayCount).toBe(true)
    fakeApi({
      'POST /copilot/chat': [429, { detail: { code: 'chat_in_progress', message: 'Wait.' } }],
    })
    await resendTurn(client, '17', state().turns['17']!)
    expect(state().turns['17']).toMatchObject({ failure: { kind: 'busy' }, mayCount: true })
  })

  it('does not mark one that never ran', async () => {
    fakeApi({
      'POST /copilot/chat': [429, { detail: { code: 'chat_in_progress', message: 'Wait.' } }],
    })
    await send('17')
    expect(state().turns['17']!.mayCount).toBe(false)
  })

  it('treats a 200 that is no answer as an outcome nobody knows', async () => {
    fakeApi({ 'POST /copilot/chat': [200, '<html>Sign in to the network</html>'] })
    await send('17')
    expect(state().turns['17']!.state).toBe('checking')
  })
})

describe('recoverTurn', () => {
  async function lose(chat = '17') {
    fakeApi({ 'POST /copilot/chat': [504, { detail: 'Gateway timeout' }] })
    await send(chat)
    const turn = state().turns[chat]!
    expect(turn.state).toBe('checking')
    return `GET /copilot/questions/${turn.key}`
  }
  const look = () => recoverTurn(client, '17')
  const later = (ms: number) => vi.setSystemTime(Date.now() + ms)

  it('asks for the question by its key and shows the answer', async () => {
    await lose('new-1')
    const key = state().turns['new-1']!.key
    fakeApi({ [`GET /copilot/questions/${key}`]: [200, { state: 'answered', answer: chatOut() }] })
    await recoverTurn(client, 'new-1')
    expect(state()).toMatchObject({ active: '17', turns: {} })
    expect(messages(17)).toEqual([101, 102])
  })

  it('does not end a newer attempt with what an older lookup found', async () => {
    const path = await lose()
    let reply!: (answer: FakeResponse) => void
    const calls = fakeApi({
      [path]: () => new Promise<FakeResponse>((resolve) => (reply = resolve)),
      'POST /copilot/chat': never,
    })
    const stale = look()
    // The post comes back meanwhile, and the question is sent again.
    const old = state().turns['17']!
    state().fail('17', { kind: 'offline', message: 'Offline', retry: true })
    void resendTurn(client, '17', old)
    await vi.waitFor(() => expect(calls).toHaveLength(2))
    reply([200, { state: 'unknown' }])
    await stale
    expect(state().turns['17']!.state).toBe('waiting')
  })

  it('ends at once when the server does not know a question whose post has ended', async () => {
    const path = await lose()
    fakeApi({ [path]: [200, { state: 'unknown' }] })
    await look()
    expect(state().turns['17']).toMatchObject({
      state: 'failed',
      mayCount: true,
      failure: { kind: 'lost', message: 'No answer was saved for this question.', retry: true },
    })
  })

  it('gives a post killed by a reload a few seconds to arrive', async () => {
    const path = await lose()
    await useCopilot.persist.rehydrate()
    fakeApi({ [path]: [200, { state: 'unknown' }] })
    await look()
    expect(state().turns['17']!.state).toBe('checking')
    later(SETTLE_MS)
    await look()
    expect(state().turns['17']!.state).toBe('failed')
  })

  it('waits while the server is working on it, up to the time limit', async () => {
    const path = await lose()
    fakeApi({ [path]: [200, { state: 'running' }] })
    await look()
    expect(state().turns['17']!.state).toBe('checking')
    later(GIVE_UP_MS + 1)
    await look()
    expect(state().turns['17']).toMatchObject({ mayCount: false, failure: { kind: 'lost' } })
  })

  it.each([401, 403])('stops when the lookup is refused with %s', async (status) => {
    const path = await lose()
    fakeApi({ [path]: [status, { detail: 'Not signed in' }] })
    await look()
    expect(state().turns['17']).toMatchObject({
      state: 'failed',
      message: QUESTION,
      failure: { kind: 'session', retry: true },
    })
  })

  it('stops after the API failed a few lookups in a row', async () => {
    const path = await lose()
    const failing = () => fakeApi({ [path]: [500, { detail: 'Boom' }] })
    failing()
    for (let i = 1; i < FAILURE_TRIES; i++) await look()
    // A lookup that worked starts the count again.
    fakeApi({ [path]: [200, { state: 'running' }] })
    await look()
    failing()
    for (let i = 1; i < FAILURE_TRIES; i++) await look()
    expect(state().turns['17']!.state).toBe('checking')
    await look()
    expect(state().turns['17']!.failure!.message).toBe(
      'The app could not check for a saved answer.',
    )
  })

  it('past the time limit needs several failures in a row without the network', async () => {
    await lose()
    fakeApi({})
    for (let i = 0; i <= FAILURE_TRIES; i++) await look()
    expect(state().turns['17']!.state).toBe('checking')
    later(GIVE_UP_MS + 1)
    fakeApi({})
    await look()
    expect(state().turns['17']!.state).toBe('failed')
  })

  it('counts a 200 that is no lookup result as a failure', async () => {
    const path = await lose()
    fakeApi({ [path]: [200, '<html>Sign in to the network</html>'] })
    await look()
    expect(state().turns['17']!.state).toBe('checking')
  })
})
