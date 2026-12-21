import { QueryClientProvider } from '@tanstack/react-query'
import { useEffect, useLayoutEffect } from 'react'
import { RouterProvider } from 'react-router'

import { router } from '@/app/router'
import { TooltipProvider } from '@/components/ui/tooltip'
import { clearCacheOnUserChange, queryClient } from '@/lib/query'
import { applyAppearance, useUi } from '@/stores/ui'

export function App() {
  const theme = useUi((s) => s.theme)
  const palette = useUi((s) => s.palette)

  // A layout effect runs before any component's passive effects, so the chart re-reads the
  // tokens after the new theme is on <html>, not one toggle behind.
  useLayoutEffect(() => applyAppearance(theme, palette), [theme, palette])
  useEffect(() => clearCacheOnUserChange(), [])

  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>
  )
}
