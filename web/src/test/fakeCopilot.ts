import { vi } from 'vitest'

import type { ChatIn, Conversation, CopilotMessage } from '@/lib/copilot'
import { fixtureUsage } from '@/test/copilotFixtures'

/** What becomes of a question that is run. */
export type Fate =
  /** Saved and answered. */
  | 'answer'
  /** Saved, but the answer is lost on the way back. */
  | 'drop'
  /** Never arrives: the connection breaks at once. */
  | 'lose'
  /** Running until `finish` is called for it; the request never comes back. */
  | 'hold'
  /** The model fails after spending tokens: nothing is saved. */
  | 'fail'

/**
 * The copilot API in memory, keeping question keys as the real one does: a saved key is answered
 * again for nothing, a running one is refused. Undo with vi.unstubAllGlobals().
 */
export function fakeCopilot() {
  const conversations: Conversation[] = []
  const messages = new Map<number, CopilotMessage[]>()
  const keys = new Map<string, number>()
  const running = new Map<string, ChatIn>()
  let nextId = 100
  let gate: Promise<void> | null = null

  const server = {
    fate: 'answer' as Fate,
    /** Set to refuse every request with this status, or 'down' for no network. */
    refuse: null as number | 'down' | null,
    /** The bodies posted to /copilot/chat. */
    posts: [] as ChatIn[],
    /** Turns the model ran: each costs money. */
    runs: 0,
    /** Makes lookups wait; returns what lets them go. */
    pause() {
      let release = () => {}
      gate = new Promise<void>((resolve) => (release = resolve))
      return () => {
        gate = null
        release()
      }
    },
    /** Saves a turn, as the server does when its model has answered. */
    save(body: ChatIn) {
      const id = body.conversation_id ?? nextId++
      const at = new Date().toISOString()
      const known = conversations.find((c) => c.id === id)
      const conversation = known ?? { id, title: body.message, created_at: at, updated_at: at }
      if (!known) conversations.unshift(conversation)
      const base = { created_at: at, number_check: null, tool_calls: [], citations: [] }
      const question: CopilotMessage = {
        ...base,
        id: nextId++,
        role: 'user',
        content: body.message,
        status: null,
        topic: body.topic ?? null,
      }
      const reply: CopilotMessage = {
        ...base,
        id: nextId++,
        role: 'assistant',
        content: `The answer about ${body.instrument}.`,
        status: 'answered',
        topic: null,
      }
      messages.set(id, [...(messages.get(id) ?? []), question, reply])
      if (body.key) {
        keys.set(body.key, question.id)
        running.delete(body.key)
      }
      return out(conversation, question, reply)
    },
    finish(index: number) {
      server.save(server.posts[index]!)
    },
  }
  const usage = () => fixtureUsage({ used: server.runs, remaining: 50 - server.runs })
  const out = (
    conversation: Conversation,
    user_message: CopilotMessage,
    reply: CopilotMessage,
  ) => ({
    conversation,
    user_message,
    reply,
    usage: usage(),
  })
  const saved = (key: string) => {
    const questionId = keys.get(key)
    for (const [id, rows] of messages) {
      const at = rows.findIndex((m) => m.id === questionId)
      if (at >= 0)
        return out(
          conversations.find((c) => c.id === id)!,
          rows[at]!,
          rows[at + 1]!,
        )
    }
    return null
  }

  function post(body: ChatIn): [number, unknown] | 'never' {
    server.posts.push(body)
    if (body.key) {
      const before = saved(body.key)
      if (before) return [200, before]
      if (running.has(body.key)) return [409, { detail: { code: 'answer_in_progress' } }]
    }
    if (server.fate === 'lose') throw new TypeError('Failed to fetch')
    server.runs++
    if (server.fate === 'fail') return [502, { detail: 'The model service failed.' }]
    if (server.fate === 'hold') {
      if (body.key) running.set(body.key, body)
      return 'never'
    }
    const answer = server.save(body)
    return server.fate === 'drop' ? [504, { detail: 'Gateway timeout' }] : [200, answer]
  }

  function get(path: string): [number, unknown] {
    const question = /^\/copilot\/questions\/(.+)$/.exec(path)
    if (question) {
      const answer = saved(question[1]!)
      if (answer) return [200, { state: 'answered', answer }]
      return [200, { state: running.has(question[1]!) ? 'running' : 'unknown' }]
    }
    if (path === '/copilot/usage') return [200, usage()]
    if (path === '/copilot/conversations') return [200, { conversations }]
    const id = Number(/^\/copilot\/conversations\/(\d+)$/.exec(path)?.[1])
    const conversation = conversations.find((c) => c.id === id)
    if (!conversation) return [404, { detail: 'Not found' }]
    return [200, { conversation, messages: messages.get(id), has_more: false }]
  }

  vi.stubGlobal('fetch', async (input: string | URL, init: RequestInit = {}) => {
    const path = new URL(input).pathname
    const method = init.method ?? 'GET'
    if (method === 'GET' && gate) await gate
    if (server.refuse === 'down') throw new TypeError('Failed to fetch')
    const answer: [number, unknown] | 'never' =
      server.refuse !== null
        ? [server.refuse, { detail: 'Sign in again.' }]
        : method === 'POST'
          ? post(JSON.parse(String(init.body)) as ChatIn)
          : get(path)
    if (answer === 'never') {
      return new Promise<Response>((_, reject) => {
        init.signal?.addEventListener('abort', () =>
          reject(new DOMException('Aborted', 'AbortError')),
        )
      })
    }
    const [status, payload] = answer
    return new Response(JSON.stringify(payload), {
      status,
      headers: { 'content-type': 'application/json' },
    })
  })
  return server
}
