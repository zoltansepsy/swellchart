import { MotionConfig } from 'motion/react'
import { useEffect } from 'react'

import { useLayout } from '@/app/layout'
import { ShellLayout } from '@/app/shell/ShellLayout'
import { useDefaultInstrument } from '@/app/useDefaultInstrument'
import { useLandscapeChart } from '@/app/useLandscapeChart'
import { useShortcuts } from '@/app/useShortcuts'
import { TooltipProvider } from '@/components/ui/tooltip'
import { useMe } from '@/features/auth/me'
import { useRealtimeEvents } from '@/features/live/useRealtimeEvents'
import { useUi } from '@/stores/ui'

/** The route element of every signed-in screen: wires the shell's hooks and renders its frame. */
export function AppShell() {
  const layout = useLayout()
  const me = useMe()
  // A selection opens only the surface this layout shows.
  useEffect(() => useUi.getState().setLayoutMode(layout.mode), [layout.mode])
  useShortcuts()
  useRealtimeEvents(me.data?.user_id)
  useDefaultInstrument()
  useLandscapeChart(layout.fullscreenChart)
  // Here rather than in App, so that the sign-in page loads neither library.
  return (
    <MotionConfig reducedMotion="user">
      <TooltipProvider>
        <ShellLayout layout={layout} />
      </TooltipProvider>
    </MotionConfig>
  )
}
