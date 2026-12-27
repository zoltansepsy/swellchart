import { useQueryClient } from '@tanstack/react-query'
import { Bot, MessageSquareOff } from 'lucide-react'
import { useLayoutEffect, useMemo, useRef } from 'react'

import type { LayoutMode } from '@/app/layout'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { ListSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { copilotKeys, useConversation } from '@/features/copilot/panel/api'
import { Composer } from '@/features/copilot/panel/Composer'
import { Question, Reply } from '@/features/copilot/panel/Message'
import { PendingTurn } from '@/features/copilot/panel/PendingTurn'
import { resendTurn, sendTurn } from '@/features/copilot/panel/turns'
import { TOUCH_HEIGHT } from '@/features/copilot/touch'
import { gapMarketFor } from '@/features/gaps/chart/markets'
import { isBitcoin, plainName, useInstruments } from '@/features/instruments/instruments'
import { ApiError } from '@/lib/api'
import { refLabel, type Conversation, type CopilotMessage } from '@/lib/copilot'
import { formatClock } from '@/lib/format'
import { isNewChat, useCopilot, type CopilotTopic } from '@/stores/copilot'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

/** A question's topic, as the message keeps it, with a title for the composer. */
const topicOf = (m: CopilotMessage): CopilotTopic | null =>
  m.topic && { ...m.topic, title: refLabel(m.topic) }

/** Another coin and the index have no wave counts: ask about the gaps, which they have. */
const gapQuestions = (name: string) => [
  `Which open ${name} CME gaps are closest to the price?`,
  `How often have ${name} CME gaps filled?`,
]

function Suggestions({ chat }: { chat: string }) {
  const tf = useUi((s) => s.timeframe)
  const instrument = useUi((s) => s.instrument)
  const instruments = useInstruments().data ?? []
  const other = instrument !== null && !isBitcoin(instrument)
  const market = instruments.find((i) => i.key === instrument)
  // Only where there are gaps to ask about: a question the copilot refuses still costs a message.
  const hasGaps = market !== undefined && gapMarketFor(market, instruments) !== null
  const questions = other
    ? hasGaps
      ? gapQuestions(plainName(market.symbol))
      : []
    : [
        `Why is the top ${tf} count ranked first?`,
        'Summarise all timeframes in five lines.',
        'Which open CME gaps sit inside a target zone?',
        `What would invalidate the leading ${tf} count?`,
      ]
  return (
    <EmptyState
      compact
      icon={Bot}
      title="Ask about the analysis"
      action={
        questions.length > 0 && (
          <ul className="flex w-full flex-col gap-2">
            {questions.map((q) => (
              <li key={q}>
                <Button
                  variant="outline"
                  size="sm"
                  className={cn('h-auto w-full py-1.5 text-left whitespace-normal', TOUCH_HEIGHT)}
                  // Fills the field: the user decides whether to send.
                  onClick={() => {
                    useCopilot.getState().setDraft(chat, { text: q, prefill: null })
                    useCopilot.getState().requestFocus()
                  }}
                >
                  {q}
                </Button>
              </li>
            ))}
          </ul>
        )
      }
    >
      Answers use only this app&apos;s counts, gaps, plans and sizing.
      {other && ' Counts and plans are for Bitcoin only.'}
    </EmptyState>
  )
}

const NEAR_END_PX = 80

export function Chat({ mode }: { mode: LayoutMode }) {
  const client = useQueryClient()
  const chat = useCopilot((s) => s.active)
  const turn = useCopilot((s) => s.turns[s.active])
  const id = isNewChat(chat) ? null : Number(chat)
  const query = useConversation(id)
  const messages = useMemo(
    () => query.data?.pages.toReversed().flatMap((p) => p.messages) ?? [],
    [query.data],
  )
  const loaded = id === null || query.data !== undefined
  const gone = query.error instanceof ApiError && query.error.status === 404

  const scroller = useRef<HTMLDivElement>(null)
  const nearEnd = useRef(true)
  const before = useRef<{ height: number; top: number } | null>(null)
  const seen = useRef({ chat, first: 0, last: 0, turn: '', asked: '' })
  const first = messages[0]?.id ?? 0
  const last = messages.at(-1)?.id ?? 0
  const turnKey = turn?.key ?? ''

  useLayoutEffect(() => {
    const el = scroller.current
    if (!el || !loaded) return
    const was = seen.current
    seen.current = { chat, first, last, turn: turnKey, asked: turn?.message ?? '' }
    const question = messages.at(-2)
    const answered =
      was.turn !== '' && turnKey === '' && last !== was.last && question?.content === was.asked
    if (answered) {
      // A long answer reads from the start.
      if (nearEnd.current && question) {
        const node = el.querySelector<HTMLElement>(`[data-message="${question.id}"]`)
        if (node) el.scrollTop = node.offsetTop
      }
    } else if (chat !== was.chat || was.last === 0 || (turnKey !== '' && turnKey !== was.turn)) {
      el.scrollTop = el.scrollHeight
      nearEnd.current = true
    } else if (before.current && first !== was.first) {
      // Earlier messages arrived above: what was in view stays there.
      el.scrollTop = before.current.top + el.scrollHeight - before.current.height
      before.current = null
    }
  }, [chat, first, last, turnKey, turn?.message, loaded, messages])

  const earlier = () => {
    const el = scroller.current
    if (el) before.current = { height: el.scrollHeight, top: el.scrollTop }
    void query.fetchNextPage()
  }

  /** A new question with the words of an incomplete answer's. */
  const askAgain = (message: string, topic: CopilotTopic | null) => {
    // The button goes away: focus must not fall to the page.
    useCopilot.getState().requestFocus()
    void sendTurn(client, { chat, message, topic })
  }
  /** The failed question once more, to its own chat; after that was deleted, to a new one. */
  const retry = () => {
    if (!turn) return
    let target = chat
    if (turn.failure?.kind === 'gone') {
      // What was typed since then moves to the new chat: leaving forgets this one's.
      const typed = useCopilot.getState().drafts[chat]
      useCopilot.getState().dropTurn(chat)
      leave()
      target = useCopilot.getState().active
      if (typed?.text) useCopilot.getState().setDraft(target, typed)
    }
    useCopilot.getState().requestFocus()
    void resendTurn(client, target, turn)
  }
  const leave = () => {
    client.setQueryData<Conversation[]>(copilotKeys.list, (list) =>
      list?.filter((c) => c.id !== id),
    )
    client.removeQueries({ queryKey: copilotKeys.conversation(id ?? 0) })
    useCopilot.getState().forget(chat)
  }
  const edit = () => {
    if (!turn) return
    const store = useCopilot.getState()
    const lost = turn.failure?.kind === 'gone'
    const before = store.drafts[chat]
    store.dropTurn(chat)
    if (lost) leave()
    const target = useCopilot.getState().active
    // Text typed since then stays, after the question.
    const draft = lost ? before : useCopilot.getState().drafts[target]
    const typed = draft?.text && draft.text !== turn.message ? `\n\n${draft.text}` : ''
    store.setDraft(target, {
      text: turn.message + typed,
      topic: draft?.topic ?? turn.topic,
      prefill: null,
    })
    store.requestFocus()
  }

  let body
  if (gone && !turn) {
    body = (
      <EmptyState
        compact
        icon={MessageSquareOff}
        title="This conversation was deleted"
        action={
          <Button variant="outline" className={TOUCH_HEIGHT} onClick={leave}>
            New chat
          </Button>
        }
      />
    )
  } else if (!loaded && !turn) {
    body = query.isError ? (
      <ErrorState
        compact
        error={query.error}
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    ) : (
      <ListSkeleton label="conversation" />
    )
  } else if (messages.length === 0 && !turn) {
    body = <Suggestions chat={chat} />
  } else {
    body = (
      <div className="flex flex-col gap-4 p-3">
        {query.hasNextPage && (
          <Button
            variant="ghost"
            size="sm"
            className={cn('self-center', TOUCH_HEIGHT)}
            disabled={query.isFetchingNextPage}
            onClick={earlier}
          >
            Show earlier messages
          </Button>
        )}
        {messages.map((m, i) => {
          if (m.role === 'user') {
            return (
              <Question
                key={m.id}
                id={m.id}
                label={`You, ${formatClock(m.created_at)}`}
                content={m.content}
                topic={m.topic}
              />
            )
          }
          const asked = messages[i - 1]
          return (
            <Reply
              key={m.id}
              message={m}
              onAskAgain={
                asked?.role === 'user' && !turn
                  ? () => askAgain(asked.content, topicOf(asked))
                  : undefined
              }
            />
          )
        })}
        {turn && <PendingTurn turn={turn} onAskAgain={() => void retry()} onEdit={edit} />}
      </div>
    )
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div
        ref={scroller}
        data-testid="copilot-messages"
        className="relative min-h-0 flex-1 overflow-y-auto"
        onScroll={(e) => {
          const el = e.currentTarget
          nearEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight <= NEAR_END_PX
        }}
      >
        {body}
      </div>
      <Composer mode={mode} loaded={loaded && !gone} />
    </div>
  )
}
