import { beforeEach, describe, expect, it } from 'vitest'

import { prefillFor } from '@/lib/copilot'
import { resetStores } from '@/test/fixtures'
import { useCopilot, type CopilotTopic, type Turn } from '@/stores/copilot'

beforeEach(resetStores)

const get = () => useCopilot.getState()
const draft = () => get().drafts[get().active]
const topic: CopilotTopic = { kind: 'scenario', id: 'a', title: 'Impulse up (1d)' }
const turn = (over: Partial<Turn> = {}): Turn => ({
  key: 'k1',
  message: 'Why?',
  topic: null,
  askedAt: 0,
  screen: { timeframe: '1d' },
  mayCount: false,
  mayHaveArrived: false,
  settleUntil: 0,
  state: 'waiting',
  failure: null,
  ...over,
})

describe('copilot store', () => {
  it('Explain fills in a question on the topic', () => {
    get().explain(topic)
    expect(get()).toMatchObject({ active: 'new-1', view: 'chat', wantFocus: true })
    expect(draft()).toEqual({
      text: prefillFor('scenario'),
      prefill: prefillFor('scenario'),
      topic,
    })
    get().explain({ kind: 'gap', id: '1', title: 'Gap' })
    expect(get().active).toBe('new-1')
    expect(draft()!.text).toBe(prefillFor('gap'))
  })

  it('Explain keeps typed text', () => {
    get().setDraft('new-1', { text: 'And the weekly?' })
    get().explain(topic)
    expect(draft()).toEqual({ text: 'And the weekly?', prefill: null, topic })
  })

  it('Explain starts a new chat from a stored one and from one already sent', () => {
    get().open('17')
    get().explain(topic)
    expect(get().active).toBe('new-2')
    get().start('new-2', turn())
    get().explain(topic)
    expect(get().active).toBe('new-3')
  })

  it('a palette question fills or appends, and blank only shows the chat', () => {
    get().setView('list')
    get().ask('  ')
    expect(get()).toMatchObject({ view: 'chat', wantFocus: true, drafts: {} })
    get().explain(topic)
    get().ask('What is gap 4?')
    expect(draft()).toEqual({ text: 'What is gap 4?', prefill: null, topic: null })
    get().ask('And gap 5?')
    expect(draft()!.text).toBe('What is gap 4?\n\nAnd gap 5?')
  })

  it('closing drops only an untouched question', () => {
    get().explain(topic)
    get().settleDraftOnClose()
    expect(draft()).toBeUndefined()
    get().explain(topic)
    get().setDraft('new-1', { text: 'My own words' })
    get().settleDraftOnClose()
    expect(draft()).toMatchObject({ text: 'My own words', topic })
  })

  it('a question that goes out leaves what is typed, as "Try again" must', () => {
    get().setDraft('17', { text: 'The next question' })
    get().start('17', turn())
    expect(get().drafts['17']!.text).toBe('The next question')
  })

  it('an answer renames the chat to the conversation, unread only if unseen', () => {
    get().setDraft('new-1', { topic })
    get().start('new-1', turn())
    expect(draft()).toEqual({ text: '', prefill: null, topic })
    get().answered('new-1', 17, false)
    expect(get()).toMatchObject({ active: '17', turns: {}, unread: ['17'] })
    expect(draft()).toMatchObject({ topic })
    get().open('17')
    expect(get().unread).toEqual([])
    get().start('17', turn())
    get().answered('17', 17, true)
    expect(get().unread).toEqual([])
    expect(get().announcement).toBe('The copilot has answered.')
  })

  it('keeps what was typed in a conversation when its answer arrives from the new chat', () => {
    get().start('new-1', turn())
    get().setDraft('17', { text: 'Typed in the conversation' })
    get().answered('new-1', 17, true)
    expect(get().drafts['17']!.text).toBe('Typed in the conversation')

    get().start('new-2', turn())
    get().setDraft('new-2', { text: 'Typed while waiting' })
    get().setDraft('18', { text: 'Typed later' })
    get().answered('new-2', 18, true)
    expect(get().drafts['18']!.text).toBe('Typed later\n\nTyped while waiting')
  })

  it('after a reload a waiting turn is checked for, and focus and announcement are not kept', async () => {
    get().start('new-1', turn())
    get().requestFocus()
    const saved = JSON.parse(sessionStorage.getItem('swellchart-copilot')!) as { state: object }
    expect(saved.state).not.toHaveProperty('wantFocus')
    expect(saved.state).not.toHaveProperty('announcement')
    await useCopilot.persist.rehydrate()
    expect(get().turns['new-1']!.state).toBe('checking')
  })

  it('belongs to one user', () => {
    get().claim('user-1')
    get().setDraft('new-1', { text: 'Mine' })
    get().claim('user-1')
    expect(draft()!.text).toBe('Mine')
    get().claim('user-2')
    expect(get().owner).toBe('user-2')
    // On the field itself: an empty object would match any drafts.
    expect(get().drafts).toEqual({})
  })

  it('forgetting the open chat starts a new one and stays on the list', () => {
    get().open('17')
    get().setView('list')
    get().forget('17')
    expect(get()).toMatchObject({ active: 'new-2', view: 'list' })
  })
})
