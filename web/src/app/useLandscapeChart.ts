import { useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { useUi } from '@/stores/ui'

/**
 * A phone turned to landscape shows the chart full screen; turned back, it returns to the screen
 * it left (spec: Layout, phone). Settings are the exception: they stay, with their bars, so that
 * nothing typed there is lost. Returns whether the full screen applies.
 */
export function useLandscapeChart(turned: boolean): boolean {
  const { pathname } = useLocation()
  const onSettings = pathname === '/settings' || pathname.startsWith('/settings/')
  const fullscreen = turned && !onSettings
  const navigate = useNavigate()
  const returnTo = useRef<string | null>(null)
  const path = useRef(pathname)
  // Declared before the effect below, so it runs first and the effect sees the current path.
  useEffect(() => {
    path.current = pathname
  })

  useEffect(() => {
    // Turned back on settings, or gone there while turned: there is nowhere to return to.
    if (onSettings) returnTo.current = null
    else if (turned) {
      const ui = useUi.getState()
      ui.setDetailSheetOpen(false)
      ui.setMarketSheetOpen(false)
      if (path.current !== '/chart') {
        returnTo.current = path.current
        void navigate('/chart', { replace: true })
      }
    } else if (returnTo.current) {
      const back = returnTo.current
      returnTo.current = null
      void navigate(back, { replace: true })
    }
  }, [turned, onSettings, navigate])

  return fullscreen
}
