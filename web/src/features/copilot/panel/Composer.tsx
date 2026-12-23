import { useQueryClient } from '@tanstack/react-query'
import { SendHorizontal, TriangleAlert, X } from 'lucide-react'
import { useEffect, useRef, type KeyboardEvent } from 'react'

import type { LayoutMode } from '@/app/layout'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { useUsage } from '@/features/copilot/panel/api'
import { capText } from '@/features/copilot/panel/failures'
import { TOUCH_ICON } from '@/features/copilot/touch'
import { sendTurn } from '@/features/copilot/panel/turns'
import { MESSAGE_MAX } from '@/lib/copilot'
import { cn } from '@/lib/utils'
import { EMPTY_DRAFT, mayTakeFocus, useCopilot } from '@/stores/copilot'

const COUNT_FROM = 3_600
const LOW_REMAINING = 10

interface ComposerProps {
  mode: LayoutMode
  /** False while the conversation's messages are not here: nothing to send into yet. */
  loaded: boolean
}

/** The question field. Nothing is sent until Send: every message costs money and counts. */
export function Composer({ mode, loaded }: ComposerProps) {
  const client = useQueryClient()
  const chat = useCopilot((s) => s.active)
  const draft = useCopilot((s) => s.drafts[s.active]) ?? EMPTY_DRAFT
  const state = useCopilot((s) => s.turns[s.active]?.state)
  const wantFocus = useCopilot((s) => s.wantFocus)
  const usage = useUsage().data
  const field = useRef<HTMLTextAreaElement>(null)
  const phone = mode === 'phone'

  useEffect(() => {
    if (!wantFocus) return
    const el = field.current
    // Not on phone: the on-screen keyboard would cover half the chat unasked.
    if (el && !phone && mayTakeFocus(el)) {
      el.focus()
      el.setSelectionRange(el.value.length, el.value.length)
    }
    useCopilot.getState().focusTaken()
  }, [wantFocus, phone])

  const length = [...draft.text].length
  const tooLong = length > MESSAGE_MAX
  const disabled =
    draft.text.trim() === '' ||
    tooLong ||
    !loaded ||
    state === 'waiting' ||
    state === 'checking' ||
    usage?.remaining === 0

  const send = () => {
    if (disabled) return
    void sendTurn(client, { chat, message: draft.text, topic: draft.topic })
    // Only Send empties the field: asking again must leave what is being typed.
    useCopilot.getState().setDraft(chat, { text: '', prefill: null })
    field.current?.focus()
  }
  const onKeyDown = (event: KeyboardEvent) => {
    if (phone || event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    send()
  }
  const low = usage !== undefined && usage.remaining <= LOW_REMAINING

  return (
    <div
      className={cn(
        'flex shrink-0 flex-col gap-2 border-t p-3',
        phone && 'pb-[max(0.75rem,env(safe-area-inset-bottom))]',
      )}
    >
      {draft.topic && (
        <p className="flex items-center gap-1 text-xs">
          <span className="min-w-0 truncate">
            <span className="text-muted-foreground">About: </span>
            {draft.topic.title}
          </span>
          <Button
            variant="ghost"
            size="icon-xs"
            className={TOUCH_ICON}
            aria-label="Remove topic"
            onClick={() => useCopilot.getState().setDraft(chat, { topic: null })}
          >
            <X />
          </Button>
        </p>
      )}
      <div className="flex items-end gap-2">
        <Textarea
          ref={field}
          rows={1}
          aria-label="Question for the copilot"
          placeholder="Ask about counts, gaps, plans or sizing"
          className="max-h-40 min-h-10 resize-none"
          value={draft.text}
          onChange={(e) => useCopilot.getState().setDraft(chat, { text: e.target.value })}
          onKeyDown={onKeyDown}
        />
        <Button
          size="icon-lg"
          className={TOUCH_ICON}
          aria-label="Send"
          disabled={disabled}
          onClick={send}
        >
          <SendHorizontal />
        </Button>
      </div>
      {length > COUNT_FROM && (
        <p className={cn('text-xs', tooLong ? 'text-destructive' : 'text-muted-foreground')}>
          {length.toLocaleString('en-US')} / {MESSAGE_MAX.toLocaleString('en-US')} characters
        </p>
      )}
      <p className={cn('text-xs', low ? 'text-warning' : 'text-muted-foreground')}>
        {low && <TriangleAlert className="mr-1 inline size-3.5 align-text-bottom" aria-hidden />}
        {usage &&
          (usage.remaining === 0
            ? `${capText(usage.limit, usage.resets_at)} · `
            : `${usage.remaining} of ${usage.limit} messages left today · `)}
        Analysis, not advice.
      </p>
    </div>
  )
}
