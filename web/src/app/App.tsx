import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useEffect } from 'react'
import { RouterProvider } from 'react-router'

import { router } from '@/app/router'
import { TooltipProvider } from '@/components/ui/tooltip'
import { applyAppearance, useUi } from '@/stores/ui'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 30_000, refetchOnWindowFocus: false },
  },
})

export function App() {
  const theme = useUi((s) => s.theme)
  const palette = useUi((s) => s.palette)

  useEffect(() => applyAppearance(theme, palette), [theme, palette])

  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>
  )
}
