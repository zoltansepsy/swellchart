import { QueryClientProvider } from '@tanstack/react-query'
import { MotionConfig } from 'motion/react'
import { useEffect, useLayoutEffect } from 'react'
import { RouterProvider } from 'react-router'

import { router } from '@/app/router'
import { resetUserScopedState } from '@/app/userState'
import { TooltipProvider } from '@/components/ui/tooltip'
import { preloadTermTexts } from '@/features/help/loadTermTexts'
import { clearCacheOnUserChange, queryClient } from '@/lib/query'
import { setThemeColor } from '@/pwa/themeColor'
import { applyAppearance, useUi } from '@/stores/ui'

export function App() {
  const theme = useUi((s) => s.theme)
  const palette = useUi((s) => s.palette)

  // A layout effect runs before any component's passive effects, so the chart re-reads the
  // tokens after the new theme is on <html>, not one toggle behind.
  useLayoutEffect(() => {
    applyAppearance(theme, palette)
    setThemeColor(theme)
  }, [theme, palette])
  useEffect(() => clearCacheOnUserChange(queryClient, resetUserScopedState), [])
  useEffect(() => preloadTermTexts(), [])

  return (
    <QueryClientProvider client={queryClient}>
      <MotionConfig reducedMotion="user">
        <TooltipProvider delayDuration={300} skipDelayDuration={200}>
          <RouterProvider router={router} />
        </TooltipProvider>
      </MotionConfig>
    </QueryClientProvider>
  )
}
