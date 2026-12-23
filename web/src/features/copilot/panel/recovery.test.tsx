/*
 * Which answer belongs to which question, through the panel and against an API that keeps question
 * keys. Every case here went wrong when the app matched saved answers by their words.
 */
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { renderCopilot } from '@/test/CopilotHarness'
import { fakeCopilot } from '@/test/fakeCopilot'
import { resetStores } from '@/test/fixtures'
import { useCopilot } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

const QUESTION = 'Why is the top 1d count ranked first?'
const BTC = 'BTCUSDT@binance-spot'
const ES = 'ES@cme-continuous'

beforeEach(() => {
  resetStores()
  vi.useFakeTimers({ now: new Date('2026-12-22T12:00:00Z'), shouldAdvanceTime: true })
  useUi.setState({ instrument: BTC, timeframe: '1d' })
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const state = () => useCopilot.getState()
const field = () => screen.getByRole('textbox', { name: 'Question for the copilot' })
const panel = () => screen.getByRole('complementary', { name: 'Copilot' })
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
/** The page was loaded again, or the tab duplicated: what waited now has to be looked up. */
const reload = () => act(() => useCopilot.persist.rehydrate() as Promise<void>)

async function ask(text = QUESTION) {
  await userEvent.type(field(), text)
  await userEvent.keyboard('{Enter}')
}

describe('two questions with the same words', () => {
  it('each get their own answer when one tab asks about two markets', async () => {
    const server = fakeCopilot()
    server.fate = 'hold'
    await renderCopilot({ seed: { conversations: [] } })
    await ask()
    act(() => {
      state().newChat()
      useUi.setState({ instrument: ES })
    })
    await ask()
    server.finish(1)
    server.finish(0)
    await reload()
    await wait(20_000)

    expect(state().turns).toEqual({})
    const answers: string[] = []
    for (const chat of state().unread.concat(state().active)) {
      act(() => state().open(chat))
      await wait(100)
      answers.push(within(panel()).getByRole('article', { name: /^Copilot, / }).textContent!)
    }
    expect(new Set(answers.map((a) => (a.includes(ES) ? ES : BTC)))).toEqual(new Set([BTC, ES]))
  })

  it('are not mixed up with the one another device asked', async () => {
    const server = fakeCopilot()
    await renderCopilot({ seed: { conversations: [] } })
    // The phone, 4 minutes ago, after this tab had loaded its list.
    server.save({ key: crypto.randomUUID(), message: QUESTION, instrument: ES, timeframe: '1d' })
    server.fate = 'hold'
    await ask()
    await reload()
    await wait(30_000)
    expect(panel()).not.toHaveTextContent(`The answer about ${ES}`)

    server.finish(0)
    await wait(20_000)
    expect(within(panel()).getByRole('article', { name: /^Copilot, / })).toHaveTextContent(BTC)
  })
})

describe('asking again', () => {
  it('goes to the conversation of the question, whatever is opened meanwhile', async () => {
    const server = fakeCopilot()
    await renderCopilot({ seed: { conversations: [] } })
    await ask('First?')
    await wait(100)
    const mine = state().active
    act(() => state().newChat())
    await ask('Other?')
    await wait(100)
    const other = state().active

    act(() => state().open(mine))
    await wait(100)
    server.fate = 'lose'
    await ask()
    await wait(100)
    server.fate = 'answer'
    const release = server.pause()
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    act(() => state().open(other))
    release()
    await wait(1_000)

    const sent = server.posts.filter((p) => p.message === QUESTION)
    expect(sent.map((p) => String(p.conversation_id))).toEqual([mine, mine])
    expect(state().turns).toEqual({})
  })

  it('after a refused lookup does not pay for a saved answer again', async () => {
    const server = fakeCopilot()
    server.fate = 'drop'
    await renderCopilot({ seed: { conversations: [] } })
    const release = server.pause()
    await ask()
    server.refuse = 401
    release()
    await wait(1_000)
    server.refuse = null
    server.fate = 'answer'
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await wait(1_000)
    expect(server.runs).toBe(1)
    expect(within(panel()).getByRole('article', { name: /^Copilot, / })).toHaveTextContent(BTC)
  })

  it('shows why it failed this time', async () => {
    const server = fakeCopilot()
    server.fate = 'lose'
    await renderCopilot({ seed: { conversations: [] } })
    await ask()
    await wait(100)
    expect(panel()).toHaveTextContent('Check your connection')
    server.refuse = 401
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await wait(1_000)
    expect(panel()).not.toHaveTextContent('Check your connection')
    expect(state().turns[state().active]!.failure!.kind).toBe('session')
  })
})

describe('checking', () => {
  it('shows the answer in a duplicated tab after the first tab has had it', async () => {
    const server = fakeCopilot()
    server.fate = 'hold'
    await renderCopilot({ seed: { conversations: [] } })
    await ask()
    server.finish(0)
    await reload()
    await wait(6 * 60_000)
    expect(state().turns).toEqual({})
    expect(within(panel()).getByRole('article', { name: /^Copilot, / })).toHaveTextContent(BTC)
  })

  it('does not end on one failed lookup after the computer has slept', async () => {
    const server = fakeCopilot()
    server.fate = 'hold'
    await renderCopilot({ seed: { conversations: [] } })
    await ask()
    server.finish(0)
    server.refuse = 'down'
    vi.setSystemTime(Date.now() + 60 * 60_000)
    await reload()
    await wait(100)
    server.refuse = null
    await wait(20_000)
    expect(state().turns).toEqual({})
    await waitFor(() =>
      expect(within(panel()).getByRole('article', { name: /^Copilot, / })).toHaveTextContent(BTC),
    )
  })
})

describe('editing a question', () => {
  const line = 'An edited question counts as another message.'

  it('says that it counts when the first may have arrived', async () => {
    const server = fakeCopilot()
    server.fate = 'lose'
    await renderCopilot({ seed: { conversations: [] } })
    await ask()
    await wait(100)
    expect(panel()).toHaveTextContent(line)
  })

  it('says nothing of it when the API refused the question', async () => {
    const server = fakeCopilot()
    server.refuse = 401
    await renderCopilot({ seed: { conversations: [] } })
    await ask()
    await wait(100)
    expect(screen.getByRole('button', { name: 'Edit question' })).toBeInTheDocument()
    expect(panel()).not.toHaveTextContent(line)
  })
})

describe('a conversation deleted while its question ran', () => {
  it.each(['Try again', 'Edit question'])('keeps what was typed at "%s"', async (button) => {
    const server = fakeCopilot()
    await renderCopilot({ seed: { conversations: [] } })
    await ask('First?')
    await wait(100)
    server.refuse = 404
    await ask()
    await wait(100)
    await userEvent.type(field(), 'The next question')
    server.refuse = null
    await userEvent.click(screen.getByRole('button', { name: button }))
    await wait(1_000)
    expect((field() as HTMLTextAreaElement).value).toContain('The next question')
  })
})
