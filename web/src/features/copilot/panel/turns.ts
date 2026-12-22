/** Sending a question and finding its answer. Plain functions: nothing here needs the drawer. */
import type { InfiniteData, QueryClient } from '@tanstack/react-query'

import { copilotKeys } from '@/features/copilot/panel/api'
import { classify } from '@/features/copilot/panel/failures'
import { ApiError } from '@/lib/api'
import {
  fetchConversation,
  fetchConversations,
  postChat,
  type ChatIn,
  type ChatOut,
  type Conversation,
  type ConversationDetail,
  type CopilotMessage,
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
/** Lookups in a row the API may fail before checking ends. */
export const SERVER_ERROR_TRIES = 3

const CHECK_TIMEOUT_MS = 30_000
/** Ids of saved questions some turn already has as its answer, shared with the other tabs. */
const CLAIMED_KEY = 'swellchart-copilot-claimed'
const CLAIMED_KEPT = 50
/** The API takes only these instrument keys. */
const INSTRUMENT = /^[A-Za-z0-9._-]{1,32}@[a-z0-9-]{1,32}$/

type Pages = InfiniteData<ConversationDetail, number | null>
type Answer = Pick<ChatOut, 'conversation' | 'user_message' | 'reply'> & Partial<ChatOut>
type BaselineKey = 'afterConversation' | 'afterMessage'

/** The turn is still the one that asked: not dropped, replaced or cleared with the user. */
const isCurrent = (chat: ChatKey, key: string) => useCopilot.getState().turns[chat]?.key === key

/**
 * The newest ids known before asking: the question and its conversation get higher ones. Null when
 * the cache cannot tell, and then recovery never guesses which saved answer is this turn's.
 */
function baseline(client: QueryClient, chat: ChatKey): Pick<Turn, BaselineKey> {
  if (isNewChat(chat)) {
    const list = client.getQueryData<Conversation[]>(copilotKeys.list)
    return {
      afterConversation: list ? Math.max(0, ...list.map((c) => c.id)) : null,
      afterMessage: null,
    }
  }
  const cached = client.getQueryData<Pages>(copilotKeys.conversation(Number(chat)))
  const ids = cached?.pages.flatMap((p) => p.messages.map((m) => m.id))
  return { afterConversation: null, afterMessage: ids ? Math.max(0, ...ids) : null }
}

function claimed(): number[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(CLAIMED_KEY) ?? '[]')
    return Array.isArray(saved) ? saved.filter((id) => typeof id === 'number') : []
  } catch {
    return []
  }
}

function claim(id: number) {
  try {
    const ids = [...claimed().filter((c) => c !== id), id].slice(-CLAIMED_KEPT)
    localStorage.setItem(CLAIMED_KEY, JSON.stringify(ids))
  } catch {
    // Without storage, two tabs asking the same thing are not told apart.
  }
}

/** Keeps the higher count of one day: an older turn can finish after a newer one. */
function setUsage(client: QueryClient, usage: Usage) {
  client.setQueryData<Usage>(copilotKeys.usage, (known) =>
    known && known.used > usage.used && Date.parse(known.resets_at) === Date.parse(usage.resets_at)
      ? known
      : usage,
  )
}

/** Writes an answer into the cache and closes its turn. */
async function applyAnswer(client: QueryClient, chat: ChatKey, key: string, out: Answer) {
  const { id } = out.conversation
  const conversationKey = copilotKeys.conversation(id)
  // An older response still on its way must not overwrite this.
  await client.cancelQueries({ queryKey: conversationKey })
  await client.cancelQueries({ queryKey: copilotKeys.list })
  if (!isCurrent(chat, key)) return
  claim(out.user_message.id)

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
  } else {
    // A load that was just cancelled starts again.
    void client.invalidateQueries({ queryKey: conversationKey })
  }

  if (client.getQueryData(copilotKeys.list)) {
    client.setQueryData<Conversation[]>(copilotKeys.list, (list = []) => [
      out.conversation,
      ...list.filter((c) => c.id !== id),
    ])
  } else void client.invalidateQueries({ queryKey: copilotKeys.list })

  if (out.usage) setUsage(client, out.usage)
  else void client.invalidateQueries({ queryKey: copilotKeys.usage })

  // Last, in the same tick as the cache writes: the pending question gives way to the answer.
  const copilot = useCopilot.getState()
  const seen = useUi.getState().copilotOpen && copilot.view === 'chat' && copilot.active === chat
  copilot.answered(chat, id, seen)
}

export async function sendTurn(
  client: QueryClient,
  { chat, message, topic }: { chat: ChatKey; message: string; topic: CopilotTopic | null },
): Promise<void> {
  const current = useCopilot.getState().turns[chat]
  const text = message.trim()
  if (text === '' || (current && current.state !== 'failed')) return

  const turn: Turn = {
    key: crypto.randomUUID(),
    message: text,
    topic,
    askedAt: Date.now(),
    ...baseline(client, chat),
    state: 'waiting',
    failure: null,
  }
  useCopilot.getState().start(chat, turn)

  const { instrument, timeframe } = useUi.getState()
  const body: ChatIn = {
    message: text,
    ...(isNewChat(chat) ? {} : { conversation_id: Number(chat) }),
    ...(topic ? { topic: { kind: topic.kind, id: topic.id } } : {}),
    ...(instrument && INSTRUMENT.test(instrument) ? { instrument } : {}),
    timeframe,
  }

  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), ANSWER_TIMEOUT_MS)
  const unsubscribe = useCopilot.subscribe(() => {
    if (!isCurrent(chat, turn.key)) controller.abort()
  })
  let out: ChatOut
  try {
    out = await postChat(body, controller.signal)
  } catch (error) {
    if (!isCurrent(chat, turn.key)) return
    const found = classify(error, Date.now() - turn.askedAt)
    if (found.outcome === 'unknown') useCopilot.getState().checking(chat)
    else {
      if (found.cap) {
        const { limit, resets_at } = found.cap
        setUsage(client, { used: limit, limit, remaining: 0, resets_at })
      }
      useCopilot.getState().fail(chat, found.failure)
    }
    void client.invalidateQueries({ queryKey: copilotKeys.usage })
    return
  } finally {
    clearTimeout(timeout)
    unsubscribe()
  }
  if (isCurrent(chat, turn.key)) await applyAnswer(client, chat, turn.key, out)
}

type Unclear = 'baseline' | 'several'
type Lookup =
  | { answer: Answer }
  /** Not saved (yet), or no telling which saved answer is this turn's. */
  | { answer: null; unclear: Unclear | null }

const sameTopic = (a: CopilotMessage['topic'], b: CopilotTopic | null) =>
  a?.kind === b?.kind && a?.id === b?.id

/** The message asks what this turn asked, and no other turn has its answer. */
function asks(message: CopilotMessage, turn: Turn, taken: number[]): boolean {
  return (
    message.role === 'user' &&
    message.content.trim() === turn.message &&
    sameTopic(message.topic, turn.topic) &&
    !taken.includes(message.id)
  )
}

/** A question among a conversation's messages, with its reply. */
function answerAt(detail: ConversationDetail, question: CopilotMessage): Answer | null {
  const reply = detail.messages[detail.messages.indexOf(question) + 1]
  if (reply?.role !== 'assistant') return null
  return { conversation: detail.conversation, user_message: question, reply }
}

function only(answers: Answer[]): Lookup {
  if (answers.length > 1) return { answer: null, unclear: 'several' }
  return answers[0] ? { answer: answers[0] } : { answer: null, unclear: null }
}

/** Looks among what the server saved for this turn's question. */
async function lookUp(chat: ChatKey, turn: Turn, signal: AbortSignal): Promise<Lookup> {
  const after = isNewChat(chat) ? turn.afterConversation : turn.afterMessage
  if (after === null) return { answer: null, unclear: 'baseline' }
  const taken = claimed()

  if (!isNewChat(chat)) {
    const detail = await fetchConversation(Number(chat), { limit: 20 }, signal)
    return only(
      detail.messages
        .filter((m) => m.id > after && asks(m, turn, taken))
        .flatMap((m) => answerAt(detail, m) ?? []),
    )
  }
  // Ten minutes of allowance for a browser clock that runs ahead of the server's.
  const since = turn.askedAt - 10 * 60_000
  const recent = (await fetchConversations(10, signal)).filter(
    (c) => c.id > after && Date.parse(c.created_at) >= since,
  )
  const answers: Answer[] = []
  for (const conversation of recent) {
    const detail = await fetchConversation(conversation.id, { limit: 20 }, signal)
    const first = detail.messages.find((m) => m.role === 'user')
    if (!first || !asks(first, turn, taken)) continue
    const answer = answerAt(detail, first)
    if (answer) answers.push(answer)
  }
  return only(answers)
}

async function timed(chat: ChatKey, turn: Turn): Promise<Lookup> {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), CHECK_TIMEOUT_MS)
  try {
    return await lookUp(chat, turn, controller.signal)
  } finally {
    clearTimeout(timeout)
  }
}

const LOST = {
  none: 'No answer was saved for this question.',
  baseline:
    'The app cannot tell whether an answer was saved. Look in Conversations before asking again.',
  several: 'More than one saved conversation matches this question. Look in Conversations.',
  unreachable: 'The app could not check for a saved answer.',
}

/** Why checking ended without an answer. */
const lost = (why: keyof typeof LOST): Failure => ({
  kind: 'lost',
  message: LOST[why],
  retry: why !== 'several',
})

const looking = new Set<string>()
/** Lookups in a row the API failed, by turn. */
const serverErrors = new Map<string, number>()

/** For a turn that lost contact: the server saves the answer even if the connection drops. */
export async function recoverTurn(client: QueryClient, chat: ChatKey): Promise<void> {
  const turn = useCopilot.getState().turns[chat]
  if (turn?.state !== 'checking' || looking.has(turn.key)) return
  looking.add(turn.key)
  const overdue = () => Date.now() - turn.askedAt > GIVE_UP_MS
  const end = (failure: Failure) => {
    serverErrors.delete(turn.key)
    useCopilot.getState().fail(chat, failure)
  }
  try {
    const found = await timed(chat, turn)
    if (!isCurrent(chat, turn.key)) return
    serverErrors.delete(turn.key)
    if (found.answer) await applyAnswer(client, chat, turn.key, found.answer)
    else if (overdue()) end(lost(found.unclear ?? 'none'))
  } catch (error) {
    if (!isCurrent(chat, turn.key)) return
    const status = error instanceof ApiError ? error.status : 0
    // A refused session will not mend by asking again. A 404 means this chat was deleted, but not
    // for a new chat, where a candidate can be deleted while being looked at.
    if (status === 401 || status === 403 || (status === 404 && !isNewChat(chat))) {
      const refused = classify(error, 0)
      if (refused.outcome === 'failed') end(refused.failure)
      return
    }
    const failures = status >= 500 ? (serverErrors.get(turn.key) ?? 0) + 1 : 0
    serverErrors.set(turn.key, failures)
    if (failures >= SERVER_ERROR_TRIES || overdue()) end(lost('unreachable'))
  } finally {
    looking.delete(turn.key)
  }
}

/** The first send of this turn may have reached the server without the app hearing of it. */
export const mayHaveArrived = (turn: Turn) =>
  turn.state === 'checking' || ['offline', 'lost'].includes(turn.failure?.kind ?? '')

/**
 * Before such a question is sent again: looks once for its answer, and shows it if it is there.
 * True when the question should be sent.
 */
export async function lookBeforeResend(client: QueryClient, chat: ChatKey): Promise<boolean> {
  const turn = useCopilot.getState().turns[chat]
  if (!turn) return false
  try {
    const found = await timed(chat, turn)
    if (!isCurrent(chat, turn.key)) return false
    if (!found.answer) return true
    await applyAnswer(client, chat, turn.key, found.answer)
    return false
  } catch (error) {
    // Still unreachable: sending would fail too. An API that answers can be asked.
    const status = error instanceof ApiError ? error.status : 0
    return isCurrent(chat, turn.key) && (status === 404 || status >= 500)
  }
}
