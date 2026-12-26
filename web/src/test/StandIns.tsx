import { CandlestickChart, Layers, ListChecks, Settings, Waves } from 'lucide-react'
import type { RouteObject } from 'react-router'

import { ChartSkeleton } from '@/components/Skeletons'
import { EmptyState } from '@/components/EmptyState'

/** Plain stand-ins for the screens, so shell screenshots change only when the shell does. */
export const standInScreens: RouteObject[] = [
  { path: 'chart', element: <ChartSkeleton /> },
  {
    path: 'scenarios',
    element: <EmptyState icon={Waves} title="Wave counts screen" />,
  },
  { path: 'plans', element: <EmptyState icon={ListChecks} title="Plans screen" /> },
  { path: 'gaps', element: <EmptyState icon={Layers} title="Gaps screen" /> },
  { path: 'settings', element: <EmptyState icon={Settings} title="Settings screen" /> },
  { path: '*', element: <EmptyState icon={CandlestickChart} title="Screen" /> },
]
