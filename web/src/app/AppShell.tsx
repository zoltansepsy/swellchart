import { useLayout } from '@/app/layout'
import { ShellLayout } from '@/app/shell/ShellLayout'
import { useDefaultInstrument } from '@/app/useDefaultInstrument'
import { useLandscapeChart } from '@/app/useLandscapeChart'
import { useShortcuts } from '@/app/useShortcuts'
import { useMe } from '@/features/auth/me'
import { useRealtimeEvents } from '@/features/live/useRealtimeEvents'

/** The route element of every signed-in screen: wires the shell's hooks and renders its frame. */
export function AppShell() {
  const layout = useLayout()
  const me = useMe()
  useShortcuts()
  useRealtimeEvents(me.data?.user_id)
  useDefaultInstrument()
  useLandscapeChart(layout.fullscreenChart)
  return <ShellLayout layout={layout} />
}
