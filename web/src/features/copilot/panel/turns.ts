/** Sending a question and finding its answer. Plain functions: nothing here needs the drawer. */
import type { InfiniteData, QueryClient } from '@tanstack/react-query'

import { copilotKeys } from '@/features/copilot/panel/api'
import { classify, QUICK_FAIL_MS } from '@/features/copilot/panel/failures'
import { ApiError } from '@/lib/api'
import {
  fetchQuestion,
  postChat,
  type ChatIn,
  type ChatOut,
  type Conversation,
  type ConversationDetail,
  type Usage,
} from '@/lib/copilot'
import {
  isNewChat,
  useCopilot,
  type ChatKey,
  type CopilotTopic,
  type Failure,
  type Turn,
} from '@/stores/copilot'
import { useUi } from '@/stores/ui'

/** The backend's worst case for a turn is about 4.5 minutes. */
export const ANSWER_TIMEOUT_MS = 5 * 60_000
export const GIVE_UP_MS = 5.5 * 60_000
export const RECOVER_EVERY_MS = 8_000
/** Lookups in a row that may fail before checking ends. */
export const FAILURE_TRIES = 3

const CHECK_TIMEOUT_MS = 30_000
/** The API takes only these instrument keys. */
const INSTRUMENT = /^[A-Za-z0-9._-]{1,32}@[a-z0-9-]{1,32}$/

type Pages = InfiniteData<ConversationDetail, number | null>

/** The turn is still about the same question: not dropped, replaced or cleared with the user. */
const isCurrent = (chat: ChatKey, key: string) => useCopilot.getState().turns[chat]?.key === key

/** A proxy or a captive portal can answer 200 with anything. */
function isAnswer(out: unknown): out is ChatOut {
  const parts = out as Partial<ChatOut> | null | undefined
  return [parts?.conversation, parts?.user_message, parts?.reply, parts?.usage].every(
    (part) => typeof part === 'object' && part !== null,
  )
}

/** Keeps the newer day's count, and of one day the higher: turns can finish out of order. */
function setUsage(client: QueryClient, usage: Usage) {
  client.setQueryData<Usage>(copilotKeys.usage, (known) => {
    if (!known) return usage
    const newer = Date.parse(known.resets_at) - Date.parse(usage.resets_at)
    return newer > 0 || (newer === 0 && known.used > usage.used) ? known : usage
  })
}

/** Writes an answer into the cache and closes its turn. */
async function applyAnswer(client: QueryClient, chat: ChatKey, key: string, out: ChatOut) {
  const { id } = out.conversation
  const conversationKey = copilotKeys.conversation(id)
  // An older response still on its way must not overwrite this.
  await client.cancelQueries({ queryKey: conversationKey })
  await client.cancelQueries({ queryKey: copilotKeys.list })
  if (!isCurrent(chat, key)) return

  const added = [out.user_message, out.reply]
  const cached = client.getQueryData<Pages>(conversationKey)
  if (cached) {
    const known = new Set(cached.pages.flatMap((p) => p.messages.map((m) => m.id)))
    const [newest, ...older] = cached.pages
    client.setQueryData<Pages>(conversationKey, {
      ...cached,
      pages: [
        {
          ...newest!,
          conversation: out.conversation,
          messages: [...newest!.messages, ...added.filter((m) => !known.has(m.id))],
        },
        ...older,
      ],
    })
  } else if (isNewChat(chat)) {
    client.setQueryData<Pages>(conversationKey, {
      pages: [{ conversation: out.conversation, messages: added, has_more: false }],
      pageParams: [null],
    })
  }
  // The server may hold more than this tab saw: a question it gave up on, or one from another
  // device. This also starts a load that was just cancelled again.
  void client.invalidateQueries({ queryKey: conversationKey })

  if (client.getQueryData(copilotKeys.list)) {
    client.setQueryData<Conversation[]>(copilotKeys.list, (list = []) => [
      out.conversation,
      ...list.filter((c) => c.id !== id),
    ])
  } else void client.invalidateQueries({ queryKey: copilotKeys.list })

  setUsage(client, out.usage)

  // Last, in the same tick as the cache writes: the pending question gives way to the answer.
  const copilot = useCopilot.getState()
  const seen = useUi.getState().copilotOpen && copilot.view === 'chat' && copilot.active === chat
  copilot.answered(chat, id, seen)
}

/** The chart on screen, which the question is about. */
function screen(): Turn['screen'] {
  const { instrument, timeframe } = useUi.getState()
  return {
    ...(instrument && INSTRUMENT.test(instrument) ? { instrument } : {}),
    timeframe,
  }
}

export function sendTurn(
  client: QueryClient,
  { chat, message, topic }: { chat: ChatKey; message: string; topic: CopilotTopic | null },
): Promise<void> {
  const text = message.trim()
  if (text === '') return Promise.resolve()
  return post(client, chat, {
    key: crypto.randomUUID(),
    message: text,
    topic,
    screen: screen(),
    mayCount: false,
    mayHaveArrived: false,
  })
}

/**
 * Sends a question that failed once more, under the same key: if the server has its answer, or is
 * still working on it, this starts nothing and costs nothing.
 */
export function resendTurn(client: QueryClient, chat: ChatKey, turn: Turn): Promise<void> {
  return post(client, chat, turn)
}

async function post(
  client: QueryClient,
  chat: ChatKey,
  asked: Pick<Turn, 'key' | 'message' | 'topic' | 'screen' | 'mayCount' | 'mayHaveArrived'>,
): Promise<void> {
  const current = useCopilot.getState().turns[chat]
  if (current && current.state !== 'failed') return

  const { key, message, topic, mayCount, mayHaveArrived } = asked
  const turn: Turn = {
    key,
    message,
    topic,
    screen: asked.screen,
    mayCount,
    mayHaveArrived,
    askedAt: Date.now(),
    settleUntil: 0,
    state: 'waiting',
    failure: null,
  }
  failedLookups.delete(key)
  useCopilot.getState().start(chat, turn)

  const body: ChatIn = {
    key,
    message,
    ...(isNewChat(chat) ? {} : { conversation_id: Number(chat) }),
    ...(topic ? { topic: { kind: topic.kind, id: topic.id } } : {}),
    ...turn.screen,
  }

  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), ANSWER_TIMEOUT_MS)
  const unsubscribe = useCopilot.subscribe(() => {
    if (!isCurrent(chat, key)) controller.abort()
  })
  let out: ChatOut
  try {
    out = await postChat(body, controller.signal)
  } catch (error) {
    if (!isCurrent(chat, key)) return
    const elapsed = Date.now() - turn.askedAt
    const found = classify(error, elapsed)
    if (found.outcome === 'unknown') useCopilot.getState().checking(chat)
    else {
      if (found.cap) {
        const { limit, resets_at } = found.cap
        setUsage(client, { used: limit, limit, remaining: 0, resets_at })
      }
      // The turn ran and was not saved: what it spent counts, so asking again is a new message.
      const { kind } = found.failure
      const spent = kind === 'service' || (kind === 'gone' && elapsed >= QUICK_FAIL_MS)
      useCopilot.getState().fail(chat, found.failure, spent)
    }
    void client.invalidateQueries({ queryKey: copilotKeys.usage })
    return
  } finally {
    clearTimeout(timeout)
    unsubscribe()
  }
  if (!isCurrent(chat, key)) return
  if (isAnswer(out)) await applyAnswer(client, chat, key, out)
  else useCopilot.getState().checking(chat)
}

const lost = (message: string): Failure => ({ kind: 'lost', message, retry: true })
const NOT_SAVED = 'No answer was saved for this question.'
const STILL_RUNNING = 'The answer is still not ready. Ask again to look for it.'
const UNREACHABLE = 'The app could not check for a saved answer.'

const looking = new Set<string>()
/** Lookups in a row that failed, by question. */
const failedLookups = new Map<string, number>()

async function lookUp(key: string) {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), CHECK_TIMEOUT_MS)
  try {
    const found = await fetchQuestion(key, controller.signal)
    if (found?.state === 'running' || found?.state === 'unknown') return found
    if (found?.state === 'answered' && isAnswer(found.answer)) return found
    throw new TypeError('Not an answer from the API')
  } finally {
    clearTimeout(timeout)
  }
}

/** For a turn that lost contact: the server knows the question by its key. */
export async function recoverTurn(client: QueryClient, chat: ChatKey): Promise<void> {
  const turn = useCopilot.getState().turns[chat]
  if (turn?.state !== 'checking' || looking.has(turn.key)) return
  looking.add(turn.key)
  const overdue = () => Date.now() - turn.askedAt > GIVE_UP_MS
  // Ends only the attempt that was looked up: the question may have been sent again meanwhile.
  const end = (failure: Failure, spent = false) => {
    failedLookups.delete(turn.key)
    if (useCopilot.getState().turns[chat] === turn) {
      useCopilot.getState().fail(chat, failure, spent)
    }
  }
  try {
    const found = await lookUp(turn.key)
    failedLookups.delete(turn.key)
    if (found.state === 'answered') await applyAnswer(client, chat, turn.key, found.answer)
    else if (found.state === 'running') {
      if (overdue()) end(lost(STILL_RUNNING))
    } else if (Date.now() >= turn.settleUntil || overdue()) end(lost(NOT_SAVED), true)
  } catch (error) {
    const status = error instanceof ApiError ? error.status : 0
    // A refused session will not mend by asking again.
    if (status === 401 || status === 403) {
      const refused = classify(error, 0)
      if (refused.outcome === 'failed') end(refused.failure)
      return
    }
    const failures = (failedLookups.get(turn.key) ?? 0) + 1
    failedLookups.set(turn.key, failures)
    if (failures >= FAILURE_TRIES && (status >= 500 || overdue())) end(lost(UNREACHABLE))
  } finally {
    looking.delete(turn.key)
  }
}
