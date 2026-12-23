/** Mirrors backend/src/swellchart/api/copilot.py. Change both together. */
import { api } from '@/lib/api'
import type { Timeframe } from '@/lib/contract'

export type RefKind = 'scenario' | 'gap' | 'plan'
export interface CopilotRef {
  kind: RefKind
  id: string
}
export type TurnStatus = 'answered' | 'refused' | 'incomplete'
export interface NumberCheck {
  status: 'passed' | 'regenerated' | 'stripped' | 'skipped'
  removed: string[]
  note: string | null
}
export interface CopilotMessage {
  id: number
  role: 'user' | 'assistant'
  content: string
  created_at: string
  status: TurnStatus | null
  number_check: NumberCheck | null
  topic: CopilotRef | null
  tool_calls: { name: string; input: Record<string, unknown>; ok: boolean }[]
  citations: CopilotRef[]
}
export interface Conversation {
  id: number
  title: string
  created_at: string
  updated_at: string
}
export interface Usage {
  used: number
  limit: number
  remaining: number
  resets_at: string
}
export interface ChatIn {
  /** The app's own name for the question: posted twice, it is answered once. */
  key?: string
  conversation_id?: number | null
  message: string
  topic?: CopilotRef | null
  instrument?: string | null
  timeframe?: Timeframe | null
}
export interface ChatOut {
  conversation: Conversation
  user_message: CopilotMessage
  reply: CopilotMessage
  usage: Usage
}
export type QuestionState =
  { state: 'answered'; answer: ChatOut } | { state: 'running' } | { state: 'unknown' }
export interface ConversationDetail {
  conversation: Conversation
  /** Oldest first. */
  messages: CopilotMessage[]
  has_more: boolean
}

/** Counted as code points (`[...text].length`), as the API counts them. */
export const MESSAGE_MAX = 4000

export const postChat = (body: ChatIn, signal?: AbortSignal) =>
  api<ChatOut>('/copilot/chat', { method: 'POST', body: JSON.stringify(body), signal })

export const fetchQuestion = (key: string, signal?: AbortSignal) =>
  api<QuestionState>(`/copilot/questions/${encodeURIComponent(key)}`, { signal })

export const fetchConversations = async (limit = 200, signal?: AbortSignal) => {
  const found = await api<{ conversations: Conversation[] }>(
    `/copilot/conversations?limit=${limit}`,
    { signal },
  )
  return found.conversations
}

export const fetchConversation = (
  id: number,
  { before, limit }: { before?: number; limit?: number } = {},
  signal?: AbortSignal,
) => {
  const params = new URLSearchParams()
  if (limit !== undefined) params.set('limit', String(limit))
  if (before !== undefined) params.set('before', String(before))
  const query = params.size > 0 ? `?${params}` : ''
  return api<ConversationDetail>(`/copilot/conversations/${id}${query}`, { signal })
}

export const deleteConversation = (id: number) =>
  api<void>(`/copilot/conversations/${id}`, { method: 'DELETE' })

export const fetchUsage = (signal?: AbortSignal) => api<Usage>('/copilot/usage', { signal })

/** "1d #123" for btcusdt-binance-spot-1d-000123, "Gap 4512", "Plan 17"; an unknown shape shows the id. */
export function refLabel({ kind, id }: CopilotRef): string {
  if (kind === 'gap') return `Gap ${id}`
  if (kind === 'plan') return `Plan ${id}`
  const found = /-(\d+[mhdw])-0*(\d+)$/.exec(id)
  return found ? `${found[1]} #${found[2]}` : id
}

/** The question Explain fills in. */
export function prefillFor(kind: RefKind): string {
  return {
    scenario:
      'Explain this count: why it ranks where it does, what would invalidate it, and the main alternative.',
    gap: 'Explain this gap: where it comes from, how much is filled, and how often gaps like it fill.',
    plan: 'Explain this plan: why it was made, what would invalidate it, and what to watch.',
  }[kind]
}
