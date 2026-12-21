import { useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { useUi } from '@/stores/ui'

/**
 * A phone turned to landscape shows the chart full screen; turned back, it returns to the screen
 * it left (spec: Layout, phone).
 */
export function useLandscapeChart(fullscreen: boolean) {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const returnTo = useRef<string | null>(null)
  const path = useRef(pathname)
  // Declared before the effect below, so it runs first and the effect sees the current path.
  useEffect(() => {
    path.current = pathname
  })

  useEffect(() => {
    if (fullscreen) {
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
  }, [fullscreen, navigate])
}
