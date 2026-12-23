import { History, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { ListSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { useConversations, useDeleteConversation } from '@/features/copilot/panel/api'
import { TOUCH_HEIGHT, TOUCH_ICON } from '@/features/copilot/touch'
import type { Conversation } from '@/lib/copilot'
import { formatClock } from '@/lib/format'
import { isNewChat, useCopilot, type ChatKey } from '@/stores/copilot'

const ROW =
  'flex min-w-0 flex-1 flex-col items-start gap-0.5 rounded-lg px-2 py-2 text-left outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50 aria-[current]:bg-accent'

function Tag({ children }: { children: string }) {
  return <span className="rounded-md border px-1.5 text-xs text-muted-foreground">{children}</span>
}

function OpenButton({
  chat,
  title,
  when,
  tags,
}: {
  chat: ChatKey
  title: string
  when?: string
  tags: string[]
}) {
  const current = useCopilot((s) => s.active === chat)
  return (
    <button
      type="button"
      data-open
      className={ROW}
      aria-current={current || undefined}
      onClick={() => useCopilot.getState().open(chat)}
    >
      <span className="w-full truncate text-sm">{title}</span>
      <span className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
        {when && <span className="price">{when}</span>}
        {tags.map((t) => (
          <Tag key={t}>{t}</Tag>
        ))}
      </span>
    </button>
  )
}

function Row({
  conversation,
  onDeleted,
}: {
  conversation: Conversation
  /** Called with the row's position, before it goes, to move focus on. */
  onDeleted: () => void
}) {
  const chat = String(conversation.id)
  const unread = useCopilot((s) => s.unread.includes(chat))
  const state = useCopilot((s) => s.turns[chat]?.state)
  const pending = state === 'waiting' || state === 'checking'
  const [confirming, setConfirming] = useState(false)
  const remove = useDeleteConversation()
  const keep = useRef<HTMLButtonElement>(null)
  const trash = useRef<HTMLButtonElement>(null)
  const wasConfirming = useRef(false)

  useEffect(() => {
    if (confirming) keep.current?.focus()
    else if (wasConfirming.current) trash.current?.focus()
    wasConfirming.current = confirming
  }, [confirming])

  const tags = [...(unread ? ['New answer'] : []), ...(pending ? ['Answering…'] : [])]
  const escape = (event: KeyboardEvent) => {
    if (event.key !== 'Escape') return
    // Only the question is cancelled, not the panel.
    event.preventDefault()
    event.stopPropagation()
    setConfirming(false)
  }

  return (
    <li className="flex items-center gap-1">
      {confirming ? (
        <div className="flex flex-1 flex-col gap-1.5 rounded-lg border p-2" onKeyDown={escape}>
          <p className="text-sm">Delete this conversation?</p>
          <p className="truncate text-xs text-muted-foreground">{conversation.title}</p>
          {remove.isError && (
            <p role="alert" className="text-xs text-destructive">
              Could not delete this conversation. Try again.
            </p>
          )}
          <div className="flex gap-2">
            <Button
              variant="destructive"
              size="sm"
              className={TOUCH_HEIGHT}
              disabled={remove.isPending}
              onClick={() => {
                onDeleted()
                remove.mutate(conversation.id)
              }}
            >
              Delete
            </Button>
            <Button
              ref={keep}
              variant="outline"
              size="sm"
              className={TOUCH_HEIGHT}
              onClick={() => setConfirming(false)}
            >
              Keep
            </Button>
          </div>
        </div>
      ) : (
        <>
          <OpenButton
            chat={chat}
            title={conversation.title}
            when={formatClock(conversation.updated_at)}
            tags={tags}
          />
          {!pending && (
            <Button
              ref={trash}
              variant="ghost"
              size="icon-sm"
              className={TOUCH_ICON}
              aria-label={`Delete conversation: ${conversation.title}`}
              onClick={() => setConfirming(true)}
            >
              <Trash2 />
            </Button>
          )}
        </>
      )}
    </li>
  )
}

export function ConversationList() {
  const query = useConversations()
  const turns = useCopilot((s) => s.turns)
  const unsent = Object.entries(turns).filter(([chat]) => isNewChat(chat))
  const list = useRef<HTMLDivElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  /** Where focus goes once the deleted row has gone. */
  const next = useRef<{ id: number; index: number } | null>(null)
  const conversations = query.data

  useEffect(() => {
    const wanted = next.current
    if (!wanted || conversations?.some((c) => c.id === wanted.id)) return
    next.current = null
    const rows = list.current?.querySelectorAll<HTMLElement>('[data-open]')
    const row = rows?.[Math.min(wanted.index, rows.length - 1)]
    if (row) row.focus()
    else heading.current?.focus()
  }, [conversations])

  let body
  if (query.isPending) body = <ListSkeleton label="conversations" />
  else if (!conversations) {
    body = (
      <ErrorState
        compact
        error={query.error}
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    )
  } else if (conversations.length === 0 && unsent.length === 0) {
    body = (
      <EmptyState
        compact
        icon={History}
        title="No conversations yet"
        action={
          <Button
            variant="outline"
            className={TOUCH_HEIGHT}
            onClick={() => useCopilot.getState().newChat()}
          >
            New chat
          </Button>
        }
      >
        Your questions and their answers are kept here.
      </EmptyState>
    )
  } else {
    body = (
      <ul className="flex flex-col gap-1 p-2">
        {unsent.map(([chat, turn]) => (
          <li key={chat} className="flex">
            <OpenButton
              chat={chat}
              title={turn.message}
              tags={[turn.state === 'failed' ? 'Not answered' : 'Answering…']}
            />
          </li>
        ))}
        {conversations.map((c, i) => (
          <Row
            key={c.id}
            conversation={c}
            onDeleted={() => (next.current = { id: c.id, index: i + unsent.length })}
          />
        ))}
      </ul>
    )
  }

  return (
    <div ref={list} className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      <h3 ref={heading} tabIndex={-1} className="px-3 pt-3 text-sm font-medium outline-none">
        Conversations
      </h3>
      {body}
    </div>
  )
}
