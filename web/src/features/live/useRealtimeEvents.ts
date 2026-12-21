import { useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'

import { openEventChannel, startEventFeed } from '@/features/live/realtime'
import { supabase } from '@/lib/supabase'
import { useLive } from '@/stores/live'

/** Subscribes to live events while a member is signed in. */
export function useRealtimeEvents(userId: string | undefined) {
  const queryClient = useQueryClient()
  useEffect(() => {
    if (!userId) return undefined
    return startEventFeed({
      openChannel: (onRow, onStatus) => openEventChannel(supabase, onRow, onStatus),
      queryClient,
      live: useLive,
    })
  }, [userId, queryClient])
}
