import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useLayoutEffect } from 'react'

import type { LayoutMode } from '@/app/layout'
import { ListSkeleton } from '@/components/Skeletons'
import { useMe } from '@/features/auth/me'
import { useConversations } from '@/features/copilot/panel/api'
import { Chat } from '@/features/copilot/panel/Chat'
import { ConversationList } from '@/features/copilot/panel/ConversationList'
import { RECOVER_EVERY_MS, recoverTurn } from '@/features/copilot/panel/turns'
import { useCopilot } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

/** Looks for the answers of turns that lost contact, while the panel is there. */
function useRecovery(ready: boolean) {
  const client = useQueryClient()
  const checking = useCopilot((s) => Object.values(s.turns).some((t) => t.state === 'checking'))
  useEffect(() => {
    if (!ready || !checking) return
    const run = () => {
      for (const chat of Object.keys(useCopilot.getState().turns)) void recoverTurn(client, chat)
    }
    run()
    const timer = setInterval(run, RECOVER_EVERY_MS)
    return () => clearInterval(timer)
  }, [ready, checking, client])
}

/** The inside of the copilot drawer. Loaded on first use, with the markdown library. */
export default function CopilotPanel({ mode }: { mode: LayoutMode }) {
  const me = useMe()
  const userId = me.data?.user_id
  const ready = useCopilot((s) => userId !== undefined && s.owner === userId)
  const view = useCopilot((s) => s.view)
  const unreadHere = useCopilot((s) => s.view === 'chat' && s.unread.includes(s.active))
  const open = useUi((s) => s.copilotOpen)

  useLayoutEffect(() => {
    if (userId) useCopilot.getState().claim(userId)
  }, [userId, ready])
  useRecovery(ready)
  // Loaded with the panel: a new chat's recovery needs to know which conversations were there.
  useConversations(ready)
  useEffect(() => {
    if (open && unreadHere) useCopilot.getState().markRead(useCopilot.getState().active)
  }, [open, unreadHere])

  if (!ready) return <ListSkeleton label="copilot" />
  // No key on the chat: a new chat that gets its id must not remount.
  return view === 'list' ? <ConversationList /> : <Chat mode={mode} />
}
