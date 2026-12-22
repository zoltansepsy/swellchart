import { useContext, useEffect } from 'react'

import { useChart } from '@/features/chart/overlays/hooks'
import { CrosshairHubContext } from '@/features/mtf/crosshairSync'

/**
 * Links this chart's crosshair to the others on the same hub: a move the user makes here is
 * published; moves published by other charts are followed here. Followers never publish (the
 * controller fires user listeners only for the user's own moves), so there are no loops.
 */
export function CrosshairSyncLink({ id }: { id: string }) {
  const { controller } = useChart()
  const hub = useContext(CrosshairHubContext)
  useEffect(() => {
    if (!hub) return
    const offUser = controller.subscribeUserCursor((time, price) =>
      hub.publish({ source: id, time, price }),
    )
    const offHub = hub.subscribe((message) => {
      if (message.source !== id) controller.followCursor(message.time, message.price)
    })
    return () => {
      offUser()
      offHub()
    }
  }, [controller, hub, id])
  return null
}
