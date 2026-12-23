import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { renderCopilot } from '@/test/CopilotHarness'
import { fixtureConversation } from '@/test/copilotFixtures'
import { fakeApi, type FakeResponse } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { seedError } from '@/test/seed'
import { ApiError } from '@/lib/api'
import { copilotKeys } from '@/features/copilot/panel/api'
import { useCopilot } from '@/stores/copilot'

beforeEach(() => {
  resetStores()
  useCopilot.getState().claim('user-1')
  useCopilot.getState().setView('list')
})
afterEach(() => vi.unstubAllGlobals())

const conversations = [
  fixtureConversation({ id: 17, title: 'Newest' }),
  fixtureConversation({ id: 9, title: 'Older' }),
]
const rows = () => screen.queryAllByRole('listitem').map((li) => li.textContent)
const trash = (title: string) =>
  screen.getByRole('button', { name: `Delete conversation: ${title}` })

describe('ConversationList', () => {
  it('lists pending new chats first, then by the server order, with tags', async () => {
    useCopilot.setState({ unread: ['9'] })
    useCopilot.getState().start('new-1', {
      key: 'k',
      message: 'Still asking',
      topic: null,
      askedAt: Date.now(),
      screen: { timeframe: '1d' },
      mayCount: false,
      mayHaveArrived: false,
      settleUntil: 0,
      state: 'waiting',
      failure: null,
    })
    await renderCopilot({ seed: { conversations } })
    expect(rows()).toEqual([
      expect.stringMatching(/^Still asking.*Answering…/),
      expect.stringMatching(/^Newest/),
      expect.stringMatching(/^Older.*New answer/),
    ])
    await userEvent.click(screen.getByRole('button', { name: /^Older/ }))
    expect(useCopilot.getState()).toMatchObject({ active: '9', view: 'chat', unread: [] })
  })

  it('asks before deleting, keeps on Escape, and moves focus on', async () => {
    const calls = fakeApi({ 'DELETE /copilot/conversations/17': [204] })
    useCopilot.setState({ active: '17' })
    await renderCopilot({ seed: { conversations } })
    await userEvent.click(trash('Newest'))
    expect(screen.getByRole('button', { name: 'Keep' })).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(trash('Newest')).toHaveFocus()
    expect(screen.getByRole('complementary', { name: 'Copilot' })).toBeInTheDocument()
    expect(calls).toHaveLength(0)

    await userEvent.click(trash('Newest'))
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(rows()).toHaveLength(1))
    expect(screen.getByRole('button', { name: /^Older/ })).toHaveFocus()
    expect(useCopilot.getState()).toMatchObject({ active: 'new-2', view: 'list' })
  })

  it('says when a delete failed', async () => {
    fakeApi({ 'DELETE /copilot/conversations/9': [500, { detail: 'x' }] })
    await renderCopilot({ seed: { conversations } })
    await userEvent.click(trash('Older'))
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not delete')
  })

  it('cannot delete a chat that is being answered', async () => {
    fakeApi({ 'POST /copilot/chat': () => new Promise<FakeResponse>(() => {}) })
    useCopilot.getState().start('9', {
      key: 'k',
      message: 'More?',
      topic: null,
      askedAt: Date.now(),
      screen: { timeframe: '1d' },
      mayCount: false,
      mayHaveArrived: false,
      settleUntil: 0,
      state: 'waiting',
      failure: null,
    })
    await renderCopilot({ seed: { conversations } })
    expect(screen.queryByRole('button', { name: 'Delete conversation: Older' })).toBeNull()
  })

  it('has empty and error states', async () => {
    const { client, unmount } = await renderCopilot({ seed: { conversations: [] } })
    const panel = () => screen.getByRole('complementary')
    expect(within(panel()).getByText('No conversations yet')).toBeInTheDocument()
    unmount()
    client.clear()
    await renderCopilot({
      seed: (c) => seedError(c, copilotKeys.list, new ApiError(500, 'Boom')),
    })
    expect(await screen.findByRole('alert')).toHaveTextContent('Boom')
  })
})
