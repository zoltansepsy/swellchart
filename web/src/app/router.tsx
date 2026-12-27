import { createBrowserRouter, Navigate, type RouteObject } from 'react-router'

import { AppShell } from '@/app/AppShell'
import { RouteError } from '@/components/RouteError'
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
    path: 'road-maps',
    lazy: async () => ({
      Component: (await import('@/features/roadmap/RoadMapsScreen')).RoadMapsScreen,
    }),
  },
  {
    path: 'market-cap',
    lazy: async () => ({
      Component: (await import('@/features/marketCap/MarketCapScreen')).MarketCapScreen,
    }),
  },
  {
    path: 'news',
    lazy: async () => ({ Component: (await import('@/features/news/NewsScreen')).NewsScreen }),
  },
  {
    path: 'backtests',
    lazy: async () => ({
      Component: (await import('@/features/backtests/BacktestsScreen')).BacktestsScreen,
    }),
  },
  {
    path: 'backtests/calibration/:fitId?',
    lazy: async () => ({
      Component: (await import('@/features/backtests/calibration/CalibrationScreen'))
        .CalibrationScreen,
    }),
  },
  {
    path: 'backtests/:id',
    lazy: async () => ({
      Component: (await import('@/features/backtests/BacktestScreen')).BacktestScreen,
    }),
  },
  {
    path: 'account',
    lazy: async () => ({
      Component: (await import('@/features/account/AccountScreen')).AccountScreen,
    }),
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
    // A tab from before a deploy asks for a file that is gone: offer the reload, in the app's words.
    errorElement: <RouteError />,
    lazy: async () => ({
      Component: (await import('@/features/auth/SignInScreen')).SignInScreen,
    }),
  },
  {
    element: <RequireAuth />,
    children: [
      {
        path: '/',
        element: <AppShell />,
        errorElement: <RouteError />,
        // A screen that throws shows the error inside the shell, not instead of the whole app.
        children: [{ errorElement: <RouteError />, children: appScreens }],
      },
    ],
  },
]

export const router = createBrowserRouter(routes)
