import { createBrowserRouter, Navigate, type RouteObject } from 'react-router'

import { AppShell } from '@/app/AppShell'
import { RequireAuth } from '@/features/auth/RequireAuth'

// Screens load on demand, so the sign-in page and app shell stay small (spec: UX quality bar).
export const appScreens: RouteObject[] = [
  { index: true, element: <Navigate to="/chart" replace /> },
  {
    path: 'chart',
    lazy: async () => ({ Component: (await import('@/features/chart/ChartScreen')).ChartScreen }),
  },
  {
    path: 'scenarios',
    lazy: async () => ({
      Component: (await import('@/features/scenarios/ScenariosScreen')).ScenariosScreen,
    }),
  },
  {
    path: 'plans',
    lazy: async () => ({ Component: (await import('@/features/plans/PlansScreen')).PlansScreen }),
  },
  {
    path: 'gaps',
    lazy: async () => ({ Component: (await import('@/features/gaps/GapsScreen')).GapsScreen }),
  },
  {
    path: 'settings/:section?',
    lazy: async () => ({
      Component: (await import('@/features/settings/SettingsScreen')).SettingsScreen,
    }),
  },
  { path: '*', element: <Navigate to="/chart" replace /> },
]

export const routes: RouteObject[] = [
  {
    path: '/sign-in',
    lazy: async () => ({
      Component: (await import('@/features/auth/SignInScreen')).SignInScreen,
    }),
  },
  {
    element: <RequireAuth />,
    children: [{ path: '/', element: <AppShell />, children: appScreens }],
  },
]

export const router = createBrowserRouter(routes)
