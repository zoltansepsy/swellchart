import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { copilotKeys } from '@/features/copilot/panel/api'
import { prefillFor } from '@/lib/copilot'
import { renderCopilot } from '@/test/CopilotHarness'
import { fixtureUsage } from '@/test/copilotFixtures'
import { fakeApi, type FakeResponse } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { useCopilot } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const field = () => screen.getByRole('textbox', { name: 'Question for the copilot' })
const send = () => screen.getByRole('button', { name: 'Send' })
const stub = () => fakeApi({ 'POST /copilot/chat': () => new Promise<FakeResponse>(() => {}) })

describe('Composer', () => {
  it('sends on Enter, not on Shift+Enter or while composing', async () => {
    const calls = stub()
    await renderCopilot()
    await userEvent.type(field(), 'One{Shift>}{Enter}{/Shift}two')
    expect(field()).toHaveValue('One\ntwo')
    fireEvent.keyDown(field(), { key: 'Enter', isComposing: true })
    expect(calls).toHaveLength(0)
    await userEvent.keyboard('{Enter}')
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(field()).toHaveValue('')
    expect(field()).toHaveFocus()
    // One at a time: a second question can be typed but not sent.
    await userEvent.type(field(), 'Another')
    expect(send()).toBeDisabled()
  })

  it('on phone Enter is a new line and the button sends', async () => {
    const calls = stub()
    await renderCopilot({ mode: 'phone' })
    expect(field()).not.toHaveFocus()
    await userEvent.type(field(), 'One{Enter}two')
    expect(field()).toHaveValue('One\ntwo')
    await userEvent.click(send())
    await waitFor(() => expect(calls).toHaveLength(1))
  })

  it('counts characters as code points and stops a question that is too long', async () => {
    await renderCopilot()
    expect(send()).toBeDisabled()
    act(() => useCopilot.getState().setDraft('new-1', { text: '🚀'.repeat(3_601) }))
    expect(screen.getByText('3,601 / 4,000 characters')).toBeInTheDocument()
    expect(send()).toBeEnabled()
    act(() => useCopilot.getState().setDraft('new-1', { text: 'a'.repeat(4_001) }))
    expect(send()).toBeDisabled()
  })

  it('shows what is left of the day, and stops at none', async () => {
    const { client } = await renderCopilot({ seed: { usage: fixtureUsage() } })
    expect(screen.getByText(/47 of 50 messages left today/)).not.toHaveClass('text-warning')
    act(() => void client.setQueryData(copilotKeys.usage, fixtureUsage({ remaining: 10 })))
    expect(await screen.findByText(/10 of 50 messages left/)).toHaveClass('text-warning')
    act(() => useCopilot.getState().setDraft('new-1', { text: 'Why?' }))
    expect(send()).toBeEnabled()
    act(() => void client.setQueryData(copilotKeys.usage, fixtureUsage({ remaining: 0 })))
    expect(await screen.findByText(/You have used today's 50/)).toBeInTheDocument()
    expect(send()).toBeDisabled()
  })

  it('takes focus after Explain, with the caret at the end, and can drop the topic', async () => {
    await renderCopilot()
    act(() => field().blur())
    act(() => useUi.getState().explain({ kind: 'gap', id: '4', title: 'CME gap up' }))
    const text = prefillFor('gap')
    await waitFor(() => expect(field()).toHaveFocus())
    expect(field()).toHaveValue(text)
    expect((field() as HTMLTextAreaElement).selectionStart).toBe(text.length)
    expect(screen.getByText('CME gap up')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Remove topic' }))
    expect(screen.queryByText('CME gap up')).toBeNull()
  })
})
