import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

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
  afterId: 0,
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
