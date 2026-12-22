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
} from '@/lib/copilot'
import { isNewChat, useCopilot, type ChatKey, type CopilotTopic, type Turn } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

/** The backend's worst case for a turn is about 4.5 minutes. */
export const ANSWER_TIMEOUT_MS = 5 * 60_000
export const GIVE_UP_MS = 5.5 * 60_000
export const RECOVER_EVERY_MS = 8_000

const CHECK_TIMEOUT_MS = 30_000
/** The API takes only these instrument keys. */
const INSTRUMENT = /^[A-Za-z0-9._-]{1,32}@[a-z0-9-]{1,32}$/

type Pages = InfiniteData<ConversationDetail, number | null>
type Answer = Pick<ChatOut, 'conversation' | 'user_message' | 'reply'> & Partial<ChatOut>

/** The turn is still the one that asked: not dropped, replaced or cleared with the user. */
const isCurrent = (chat: ChatKey, key: string) => useCopilot.getState().turns[chat]?.key === key

/** The newest id already known: this turn's ids are above it. */
function newestKnownId(client: QueryClient, chat: ChatKey): number {
  const ids = isNewChat(chat)
    ? (client.getQueryData<Conversation[]>(copilotKeys.list) ?? []).map((c) => c.id)
    : (client.getQueryData<Pages>(copilotKeys.conversation(Number(chat)))?.pages ?? []).flatMap(
        (p) => p.messages.map((m) => m.id),
      )
  return Math.max(0, ...ids)
}

/** Writes an answer into the cache and closes its turn. */
async function applyAnswer(client: QueryClient, chat: ChatKey, key: string, out: Answer) {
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

  if (out.usage) client.setQueryData(copilotKeys.usage, out.usage)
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
    afterId: newestKnownId(client, chat),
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
        client.setQueryData(copilotKeys.usage, { used: limit, limit, remaining: 0, resets_at })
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

/** The saved question and its reply among a conversation's messages. */
function findAnswer(detail: ConversationDetail, turn: Turn): Answer | null {
  const { messages } = detail
  const at = messages.findIndex(
    (m) => m.role === 'user' && m.id > turn.afterId && m.content.trim() === turn.message,
  )
  const [question, reply] = [messages[at], messages[at + 1]]
  if (at < 0 || !question || reply?.role !== 'assistant') return null
  return { conversation: detail.conversation, user_message: question, reply }
}

async function lookUp(chat: ChatKey, turn: Turn, signal: AbortSignal): Promise<Answer | null> {
  if (!isNewChat(chat)) {
    return findAnswer(await fetchConversation(Number(chat), { limit: 20 }, signal), turn)
  }
  // Ten minutes of allowance for a browser clock that runs ahead of the server's.
  const since = turn.askedAt - 10 * 60_000
  const recent = (await fetchConversations(10, signal))
    .filter((c) => c.id > turn.afterId && Date.parse(c.created_at) >= since)
    .sort((a, b) => b.id - a.id)
    .slice(0, 3)
  for (const conversation of recent) {
    const detail = await fetchConversation(conversation.id, { limit: 20 }, signal)
    const first = detail.messages.find((m) => m.role === 'user')
    if (first?.content.trim() !== turn.message) continue
    const found = findAnswer(detail, turn)
    if (found) return found
  }
  return null
}

const looking = new Set<string>()

/** For a turn that lost contact: the server saves the answer even if the connection drops. */
export async function recoverTurn(client: QueryClient, chat: ChatKey): Promise<void> {
  const turn = useCopilot.getState().turns[chat]
  if (turn?.state !== 'checking' || looking.has(turn.key)) return
  looking.add(turn.key)
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), CHECK_TIMEOUT_MS)
  try {
    const found = await lookUp(chat, turn, controller.signal)
    if (!isCurrent(chat, turn.key)) return
    if (found) await applyAnswer(client, chat, turn.key, found)
    else if (Date.now() - turn.askedAt > GIVE_UP_MS) {
      useCopilot.getState().fail(chat, {
        kind: 'lost',
        message: 'No answer arrived for this question. Ask it again.',
        retry: true,
      })
    }
  } catch (error) {
    // Anything but a deleted conversation is tried again next time.
    if (error instanceof ApiError && error.status === 404 && isCurrent(chat, turn.key)) {
      const found = classify(error, 0)
      if (found.outcome === 'failed') useCopilot.getState().fail(chat, found.failure)
    }
  } finally {
    clearTimeout(timeout)
    looking.delete(turn.key)
  }
}
