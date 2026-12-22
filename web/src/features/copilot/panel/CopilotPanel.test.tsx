import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { meQueryKey } from '@/features/auth/me'
import { CopilotDrawer } from '@/features/copilot/CopilotDrawer'
import { RECOVER_EVERY_MS } from '@/features/copilot/panel/turns'
import { renderCopilot } from '@/test/CopilotHarness'
import {
  chatOut,
  fixtureConversation,
  fixtureMessage,
  fixtureReply,
  incompleteReply,
  refusedReply,
  strippedReply,
} from '@/test/copilotFixtures'
import { fakeApi, type FakeResponse } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { useCopilot, type Turn } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const QUESTION = 'Why does the bullish daily count rank first?'
const field = () => screen.getByRole('textbox', { name: 'Question for the copilot' })
const live = () => document.querySelector('[aria-live="polite"][aria-atomic="true"]')!
const reply = () => screen.findByRole('article', { name: /^Copilot, / })

const turn = (over: Partial<Turn> = {}): Turn => ({
  key: 'k1',
  message: QUESTION,
  topic: null,
  askedAt: Date.now(),
  afterConversation: 0,
  afterMessage: 0,
  state: 'failed',
  failure: { kind: 'service', message: 'The copilot failed to answer. Try again.', retry: true },
  ...over,
})

async function ask(text = QUESTION) {
  await userEvent.type(field(), text)
  await userEvent.keyboard('{Enter}')
}

describe('a turn', () => {
  it('shows the question at once, then the answer, and announces both', async () => {
    let answer: (r: FakeResponse) => void = () => {}
    fakeApi({ 'POST /copilot/chat': () => new Promise<FakeResponse>((r) => (answer = r)) })
    await renderCopilot()
    await ask()
    expect(screen.getByRole('article', { name: /^You, / })).toHaveTextContent(QUESTION)
    expect(screen.getByText(/Checking the app's data/)).toBeInTheDocument()
    expect(live()).toHaveTextContent('Question sent. Waiting for the copilot.')

    // Closing does not stop it.
    act(() => useUi.getState().setCopilotOpen(false))
    await waitFor(() => expect(screen.queryByRole('complementary')).toBeNull())
    await act(async () => answer([200, chatOut()]))
    await waitFor(() => expect(useCopilot.getState().unread).toEqual(['17']))
    expect(live()).toHaveTextContent('The copilot has answered.')

    act(() => useUi.getState().setCopilotOpen(true))
    expect(await reply()).toHaveTextContent('Numbers checked against')
    expect(screen.queryByText(/Checking the app's data/)).toBeNull()
    expect(useCopilot.getState().unread).toEqual([])
  })

  it('after a reload looks for the saved answer', async () => {
    useCopilot.getState().claim('user-1')
    useCopilot.getState().start('17', turn({ state: 'checking', failure: null }))
    const calls = fakeApi({
      'GET /copilot/conversations/17?limit=20': [
        200,
        {
          conversation: fixtureConversation(),
          messages: [fixtureMessage(), fixtureReply()],
          has_more: false,
        },
      ],
      'GET /copilot/usage': [200, chatOut().usage],
    })
    await renderCopilot({ chat: '17', seed: { messages: [] } })
    expect(await reply()).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it.each([
    ['removed numbers', strippedReply, /could not be matched.*1 removed/],
    ['a refusal', refusedReply, /I can’t help with that/],
    ['an incomplete answer', incompleteReply, /This answer is incomplete/],
  ])('shows %s', async (_, message, text) => {
    await renderCopilot({ chat: '17', seed: { messages: [fixtureMessage(), message] } })
    expect(await reply()).toHaveTextContent(text)
  })

  it('asks again for an incomplete answer, with the same question', async () => {
    const calls = fakeApi({ 'POST /copilot/chat': [200, chatOut()] })
    await renderCopilot({
      chat: '17',
      seed: {
        messages: [fixtureMessage({ topic: { kind: 'gap', id: '4' } }), incompleteReply],
      },
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Ask again' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]!.body).toMatchObject({
      message: QUESTION,
      conversation_id: 17,
      topic: { kind: 'gap', id: '4' },
    })
  })
})

describe('a failed turn', () => {
  it('can be tried again, or edited', async () => {
    let status = 502
    const calls = fakeApi({
      'POST /copilot/chat': () =>
        status === 502 ? [502, { detail: 'The model service failed.' }] : [200, chatOut()],
      'GET /copilot/usage': [200, chatOut().usage],
    })
    await renderCopilot()
    await ask()
    expect(await screen.findByText('The model service failed.', { selector: 'span' })).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'Edit question' }))
    expect(field()).toHaveValue(QUESTION)
    expect(useCopilot.getState().turns).toEqual({})
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    status = 200
    await userEvent.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await reply()).toBeInTheDocument()
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(3)
  })

  it.each([
    ['cap', false],
    ['unconfigured', false],
    ['offline', true],
  ] as const)('offers Try again for %s: %s', async (kind, retry) => {
    useCopilot.getState().claim('user-1')
    useCopilot.getState().start('new-1', turn({ failure: { kind, message: 'No.', retry } }))
    useCopilot.getState().fail('new-1', { kind, message: 'No.', retry })
    await renderCopilot()
    expect(screen.queryByRole('button', { name: 'Try again' }) !== null).toBe(retry)
    expect(screen.getByRole('button', { name: 'Edit question' })).toBeInTheDocument()
  })

  it('of a deleted conversation is asked in a new chat', async () => {
    const calls = fakeApi({ 'POST /copilot/chat': () => new Promise<FakeResponse>(() => {}) })
    useCopilot.getState().claim('user-1')
    useCopilot
      .getState()
      .start('17', turn({ failure: { kind: 'gone', message: 'Deleted.', retry: true } }))
    useCopilot.getState().fail('17', { kind: 'gone', message: 'Deleted.', retry: true })
    await renderCopilot({ chat: '17', seed: { messages: [fixtureMessage()] } })
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]!.body).not.toHaveProperty('conversation_id')
    expect(useCopilot.getState().active).toBe('new-2')
  })
})

describe('a conversation', () => {
  it('loads earlier messages above', async () => {
    fakeApi({
      'GET /copilot/conversations/17?limit=50&before=101': [
        200,
        {
          conversation: fixtureConversation(),
          messages: [fixtureMessage({ id: 1, content: 'The first question' })],
          has_more: false,
        },
      ],
    })
    await renderCopilot({
      chat: '17',
      seed: { messages: [fixtureMessage(), fixtureReply()], hasMore: true },
    })
    await userEvent.click(screen.getByRole('button', { name: 'Show earlier messages' }))
    const asked = await screen.findAllByRole('article', { name: /^You, / })
    expect(within(asked[0]!).getByText('The first question')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Show earlier messages' })).toBeNull()
  })

  it('that was deleted says so and offers a new chat', async () => {
    fakeApi({ 'GET /copilot/conversations/8?limit=50': [404, { detail: 'Not found' }] })
    await renderCopilot({ chat: '8' })
    expect(await screen.findByText('This conversation was deleted')).toBeInTheDocument()
    await userEvent.click(
      within(screen.getByRole('complementary')).getAllByRole('button', { name: 'New chat' })[1]!,
    )
    expect(screen.getByText('Ask about the analysis')).toBeInTheDocument()
  })

  it('offers questions that only fill the field', async () => {
    const calls = fakeApi({})
    await renderCopilot()
    await userEvent.click(
      screen.getByRole('button', { name: 'Why is the top 1d count ranked first?' }),
    )
    expect(field()).toHaveValue('Why is the top 1d count ranked first?')
    expect(field()).toHaveFocus()
    expect(calls).toHaveLength(0)
  })
})

/** A turn of `chat` that failed this way, as the store would hold it. */
function failedTurn(chat: string, kind: 'offline' | 'lost' | 'service', over: Partial<Turn> = {}) {
  const failure = { kind, message: 'No answer.', retry: true }
  useCopilot.getState().claim('user-1')
  useCopilot.getState().start(chat, turn({ failure, ...over }))
  useCopilot.getState().fail(chat, failure)
}

const saved = (): FakeResponse => [
  200,
  {
    conversation: fixtureConversation(),
    messages: [fixtureMessage(), fixtureReply()],
    has_more: false,
  },
]

describe('asking again', () => {
  it.each(['offline', 'lost'] as const)(
    'after %s shows the saved answer instead of paying again',
    async (kind) => {
      failedTurn('17', kind)
      const calls = fakeApi({
        'GET /copilot/conversations/17?limit=20': saved,
        'GET /copilot/usage': [200, chatOut().usage],
      })
      await renderCopilot({ chat: '17', seed: { messages: [] } })
      await userEvent.click(screen.getByRole('button', { name: /^(Try|Ask) again$/ }))
      expect(await reply()).toBeInTheDocument()
      expect(calls.some((c) => c.method === 'POST')).toBe(false)
    },
  )

  it('sends once when nothing was saved, and keeps the focus in the panel', async () => {
    failedTurn('17', 'offline')
    const calls = fakeApi({
      'GET /copilot/conversations/17?limit=20': [
        200,
        { conversation: fixtureConversation(), messages: [], has_more: false },
      ],
      'POST /copilot/chat': () => new Promise<FakeResponse>(() => {}),
    })
    await renderCopilot({ chat: '17', seed: { messages: [] } })
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1))
    expect(calls[0]!.method).toBe('GET')
    expect(field()).toHaveFocus()
  })

  it('does not send while the API cannot be reached', async () => {
    failedTurn('17', 'offline')
    const calls = fakeApi({})
    await renderCopilot({ chat: '17', seed: { messages: [] } })
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]!.method).toBe('GET')
    expect(useCopilot.getState().turns['17']!.state).toBe('failed')
  })

  it.each(['offline', 'lost', 'service'] as const)(
    'after %s says it counts as another message',
    async (kind) => {
      failedTurn('new-1', kind)
      await renderCopilot()
      expect(screen.getByText('Asking again counts as another message.')).toBeInTheDocument()
    },
  )

  it('says so under an incomplete answer too', async () => {
    await renderCopilot({ chat: '17', seed: { messages: [fixtureMessage(), incompleteReply] } })
    expect(await reply()).toHaveTextContent('Asking again counts as another message.')
  })

  it('editing keeps both the failed question and what was typed since', async () => {
    failedTurn('new-1', 'service')
    useCopilot.getState().setDraft('new-1', { text: 'And the weekly one?' })
    await renderCopilot()
    await userEvent.click(screen.getByRole('button', { name: 'Edit question' }))
    expect(field()).toHaveValue(`${QUESTION}\n\nAnd the weekly one?`)
  })
})

describe('checking for a lost answer', () => {
  it('looks again every few seconds until the answer is there', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    useCopilot.getState().claim('user-1')
    useCopilot.getState().start('17', turn({ state: 'checking', failure: null }))
    let there = false
    const calls = fakeApi({
      'GET /copilot/conversations/17?limit=20': () =>
        there
          ? saved()
          : [200, { conversation: fixtureConversation(), messages: [], has_more: false }],
      'GET /copilot/usage': [200, chatOut().usage],
    })
    await renderCopilot({ chat: '17', seed: { messages: [] } })
    await act(() => vi.advanceTimersByTimeAsync(RECOVER_EVERY_MS + 100))
    expect(calls.length).toBeGreaterThanOrEqual(2)
    there = true
    await act(() => vi.advanceTimersByTimeAsync(RECOVER_EVERY_MS))
    expect(await reply()).toBeInTheDocument()
    vi.useRealTimers()
  })

  it('announces a failure', async () => {
    fakeApi({
      'POST /copilot/chat': [502, { detail: 'The model service failed.' }],
      'GET /copilot/usage': [200, chatOut().usage],
    })
    await renderCopilot()
    await ask()
    await waitFor(() => expect(live()).toHaveTextContent('The model service failed.'))
  })
})

describe('what is in view', () => {
  it('is the start of a long answer once it arrives', async () => {
    let answer: (r: FakeResponse) => void = () => {}
    fakeApi({ 'POST /copilot/chat': () => new Promise<FakeResponse>((r) => (answer = r)) })
    // jsdom lays nothing out: every message starts 300 px down a 900 px list.
    vi.spyOn(HTMLElement.prototype, 'offsetTop', 'get').mockReturnValue(300)
    vi.spyOn(Element.prototype, 'scrollHeight', 'get').mockReturnValue(900)
    await renderCopilot()
    await ask()
    const list = screen.getByTestId('copilot-messages')
    expect(list.scrollTop).toBe(900)
    await act(async () => answer([200, chatOut()]))
    await reply()
    expect(list.scrollTop).toBe(300)
    vi.restoreAllMocks()
  })

  it('is nothing of the stored content before the app knows who is signed in', async () => {
    useCopilot.getState().claim('user-2')
    useCopilot.getState().setDraft('new-1', { text: 'Their draft' })
    useCopilot.getState().start('new-1', turn({ message: 'Their question' }))
    useUi.getState().setLayoutMode('desktop')
    useUi.getState().setCopilotOpen(true)
    const calls = fakeApi({ 'GET /me': () => new Promise<FakeResponse>(() => {}) })
    render(
      <Providers seed={(c) => c.removeQueries({ queryKey: meQueryKey })}>
        <CopilotDrawer mode="desktop" />
      </Providers>,
    )
    // Past the lazy load: the panel itself asked who is signed in.
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(screen.getByRole('status', { name: /copilot/ })).toBeInTheDocument()
    expect(screen.queryByText('Their question')).toBeNull()
    expect(screen.queryByRole('textbox')).toBeNull()
  })
})

describe('the panel holds up', () => {
  it('when an answer is nested too deep to draw: it reads as plain text', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const content = `${'>'.repeat(3_000)} deep`
    await renderCopilot({
      chat: '17',
      seed: { messages: [fixtureMessage(), fixtureReply({ content })] },
    })
    const answer = await reply()
    expect(answer.querySelector('blockquote')).toBeNull()
    expect(answer).toHaveTextContent('deep')
    expect(field()).toBeInTheDocument()
    vi.restoreAllMocks()
  })

  it('under the status bar of an installed phone app', async () => {
    await renderCopilot({ mode: 'phone' })
    const header = screen.getByRole('button', { name: 'Close copilot' }).parentElement!
    expect(header).toHaveClass('h-[calc(3.5rem+env(safe-area-inset-top))]')
  })
})
