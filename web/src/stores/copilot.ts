import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'

import type { Timeframe } from '@/lib/contract'
import { prefillFor, type CopilotRef } from '@/lib/copilot'

// Must not import stores/ui: ui imports this file.

/** A conversation id as text, or `new-<n>` for a chat the server has not stored yet. */
export type ChatKey = string
export interface CopilotTopic extends CopilotRef {
  title: string
}
export interface Draft {
  text: string
  topic: CopilotTopic | null
  /** The text Explain filled in, while it is still untouched. */
  prefill: string | null
}
export interface Failure {
  kind:
    | 'cap'
    | 'busy'
    | 'unconfigured'
    | 'offline'
    | 'gone'
    | 'rejected'
    | 'session'
    | 'lost'
    | 'service'
  message: string
  retry: boolean
}
export interface Turn {
  key: string
  message: string
  topic: CopilotTopic | null
  askedAt: number
  /** The chart that was on screen, sent with the question. */
  screen: { instrument?: string; timeframe: Timeframe }
  /** The server may have counted this question without saving an answer. */
  mayCount: boolean
  /** A send of it may have reached the server, so an edited question would be a second one. */
  mayHaveArrived: boolean
  /** Until then the server not knowing the question may only mean it is still on its way. */
  settleUntil: number
  state: 'waiting' | 'checking' | 'failed'
  failure: Failure | null
}

interface CopilotState {
  /** user_id the content belongs to. */
  owner: string | null
  view: 'chat' | 'list'
  active: ChatKey
  nextNew: number
  drafts: Record<ChatKey, Draft>
  /** At most one per chat. */
  turns: Record<ChatKey, Turn>
  unread: ChatKey[]
  /** The composer takes focus when it sees this, and clears it. Not persisted. */
  wantFocus: boolean
  /** Text for the live region. Not persisted. */
  announcement: string

  claim: (userId: string) => void
  newChat: () => void
  open: (chat: ChatKey) => void
  setView: (view: 'chat' | 'list') => void
  setDraft: (chat: ChatKey, patch: Partial<Draft>) => void
  explain: (topic: CopilotTopic) => void
  ask: (text: string) => void
  settleDraftOnClose: () => void
  requestFocus: () => void
  focusTaken: () => void
  start: (chat: ChatKey, turn: Turn) => void
  answered: (chat: ChatKey, conversationId: number, seen: boolean) => void
  checking: (chat: ChatKey) => void
  /** `spent` marks a turn the server may have counted; the mark stays with the question. */
  fail: (chat: ChatKey, failure: Failure, spent?: boolean) => void
  dropTurn: (chat: ChatKey) => void
  markRead: (chat: ChatKey) => void
  forget: (chat: ChatKey) => void
  reset: () => void
}

/** How long after a reload the killed request may still be reaching the server. */
export const SETTLE_MS = 5_000

export const EMPTY_DRAFT: Draft = { text: '', topic: null, prefill: null }

export const isNewChat = (chat: ChatKey) => chat.startsWith('new-')

function initial() {
  return {
    owner: null,
    view: 'chat' as const,
    active: 'new-1',
    nextNew: 2,
    drafts: {},
    turns: {},
    unread: [],
    wantFocus: false,
    announcement: '',
  }
}

function without<T>(record: Record<string, T>, key: string): Record<string, T> {
  const { [key]: _, ...rest } = record
  return rest
}

type Data = Pick<CopilotState, 'active' | 'nextNew' | 'drafts' | 'turns'>

/** Where Explain and a palette question go: the active chat when it is new and unsent, else a new one. */
function unsentChat(s: Data): { active: ChatKey; nextNew: number } {
  if (isNewChat(s.active) && !s.turns[s.active]) return { active: s.active, nextNew: s.nextNew }
  return { active: `new-${s.nextNew}`, nextNew: s.nextNew + 1 }
}

export const useCopilot = create<CopilotState>()(
  persist(
    (set, get) => ({
      ...initial(),

      claim: (userId) => {
        if (get().owner === userId) return
        if (get().owner !== null) get().reset()
        set({ owner: userId })
      },
      newChat: () =>
        set((s) => {
          const draft = s.drafts[s.active]
          const empty = !draft || (draft.text === '' && draft.topic === null)
          const reuse = isNewChat(s.active) && empty && !s.turns[s.active]
          return {
            ...(reuse ? {} : { active: `new-${s.nextNew}`, nextNew: s.nextNew + 1 }),
            view: 'chat',
            wantFocus: true,
          }
        }),
      open: (chat) => {
        set({ active: chat, view: 'chat', wantFocus: true })
        get().markRead(chat)
      },
      setView: (view) => set({ view }),
      setDraft: (chat, patch) =>
        set((s) => ({
          drafts: { ...s.drafts, [chat]: { ...(s.drafts[chat] ?? EMPTY_DRAFT), ...patch } },
        })),
      explain: (topic) =>
        set((s) => {
          const target = unsentChat(s)
          const draft = s.drafts[target.active] ?? EMPTY_DRAFT
          const untouched = draft.text === '' || draft.text === draft.prefill
          const prefill = prefillFor(topic.kind)
          return {
            ...target,
            drafts: {
              ...s.drafts,
              [target.active]: untouched
                ? { text: prefill, prefill, topic }
                : { ...draft, prefill: null, topic },
            },
            view: 'chat',
            wantFocus: true,
          }
        }),
      ask: (text) =>
        set((s) => {
          const question = text.trim()
          if (question === '') return { view: 'chat', wantFocus: true }
          const target = unsentChat(s)
          const draft = s.drafts[target.active] ?? EMPTY_DRAFT
          const untouched = draft.text === '' || draft.text === draft.prefill
          return {
            ...target,
            drafts: {
              ...s.drafts,
              [target.active]: untouched
                ? { text: question, prefill: null, topic: null }
                : { ...draft, text: `${draft.text}\n\n${question}`, prefill: null },
            },
            view: 'chat',
            wantFocus: true,
          }
        }),
      settleDraftOnClose: () =>
        set((s) => {
          const draft = s.drafts[s.active]
          if (!draft || draft.prefill === null || draft.text !== draft.prefill) return s
          return { drafts: without(s.drafts, s.active) }
        }),
      requestFocus: () => set({ wantFocus: true }),
      focusTaken: () => set({ wantFocus: false }),
      start: (chat, turn) =>
        set((s) => ({
          turns: { ...s.turns, [chat]: turn },
          announcement: 'Question sent. Waiting for the copilot.',
        })),
      answered: (chat, conversationId, seen) =>
        set((s) => {
          const id = String(conversationId)
          const draft = s.drafts[chat]
          const drafts = without(s.drafts, chat)
          if (draft) {
            // Text typed in the conversation itself stays, before what was typed while waiting.
            const own = chat === id ? undefined : drafts[id]
            drafts[id] = own?.text
              ? {
                  text: [own.text, draft.text].filter(Boolean).join('\n\n'),
                  topic: own.topic ?? draft.topic,
                  prefill: null,
                }
              : draft
          }
          const unread = s.unread.filter((c) => c !== chat && c !== id)
          return {
            active: s.active === chat ? id : s.active,
            drafts,
            turns: without(s.turns, chat),
            unread: seen ? unread : [...unread, id],
            announcement: 'The copilot has answered.',
          }
        }),
      checking: (chat) =>
        set((s) => {
          const turn = s.turns[chat]
          if (!turn) return s
          return {
            turns: {
              ...s.turns,
              [chat]: { ...turn, state: 'checking', failure: null, mayHaveArrived: true },
            },
            announcement: 'Lost contact while waiting. Still checking for the answer.',
          }
        }),
      fail: (chat, failure, spent = false) =>
        set((s) => {
          const turn = s.turns[chat]
          if (!turn) return s
          return {
            turns: {
              ...s.turns,
              [chat]: {
                ...turn,
                state: 'failed',
                failure,
                mayCount: turn.mayCount || spent,
                mayHaveArrived: turn.mayHaveArrived || failure.kind === 'offline',
              },
            },
            announcement: failure.message,
          }
        }),
      dropTurn: (chat) => set((s) => ({ turns: without(s.turns, chat) })),
      markRead: (chat) =>
        set((s) => (s.unread.includes(chat) ? { unread: s.unread.filter((c) => c !== chat) } : s)),
      forget: (chat) => {
        const wasActive = get().active === chat
        set((s) => ({
          drafts: without(s.drafts, chat),
          turns: without(s.turns, chat),
          unread: s.unread.filter((c) => c !== chat),
        }))
        if (!wasActive) return
        // The list stays in view: the delete was made there.
        const view = get().view
        get().newChat()
        set({ view, wantFocus: false })
      },
      reset: () => set(initial()),
    }),
    {
      name: 'swellchart-copilot',
      storage: createJSONStorage(() => sessionStorage),
      partialize: ({ owner, view, active, nextNew, drafts, turns, unread }) => ({
        owner,
        view,
        active,
        nextNew,
        drafts,
        turns,
        unread,
      }),
      // A reload kills the requests of the turns that were waiting.
      merge: (saved, current) => {
        const state = { ...current, ...(saved as Partial<CopilotState> | undefined) }
        const turns = Object.fromEntries(
          Object.entries(state.turns).map(([chat, turn]) => [
            chat,
            turn.state === 'failed'
              ? turn
              : {
                  ...turn,
                  state: 'checking' as const,
                  settleUntil: Date.now() + SETTLE_MS,
                  mayHaveArrived: true,
                },
          ]),
        )
        return { ...state, turns }
      },
    },
  ),
)

let askedFrom: Element | null = null
useCopilot.subscribe((s, was) => {
  if (s.wantFocus && !was.wantFocus) askedFrom = document.activeElement
})

/**
 * Whether the composer may still take the focus it was asked to: on a slow first load the member
 * can have gone to another field meanwhile. It may from what asked, from the page or from inside
 * the panel, and from anywhere but a text field when what asked is gone (the command palette).
 */
export function mayTakeFocus(field: HTMLElement): boolean {
  const active = document.activeElement
  if (!active || active === document.body || active === askedFrom) return true
  if (field.closest('aside, [role="dialog"]')?.contains(active)) return true
  return askedFrom?.isConnected === false && !active.matches('input, textarea, [contenteditable]')
}
