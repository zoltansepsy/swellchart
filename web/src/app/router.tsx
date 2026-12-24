import { createBrowserRouter, Navigate, type RouteObject } from 'react-router'

import { BusyScreen } from '@/components/BusyScreen'
import { RouteError } from '@/components/RouteError'

// Screens load on demand, and so does the shell around them, so the sign-in page stays small (spec:
// UX quality bar).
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
    HydrateFallback: BusyScreen,
    lazy: async () => ({
      Component: (await import('@/features/auth/SignInScreen')).SignInScreen,
    }),
  },
  {
    lazy: async () => ({ Component: (await import('@/features/auth/RequireAuth')).RequireAuth }),
    HydrateFallback: BusyScreen,
    errorElement: <RouteError />,
    children: [
      {
        path: '/',
        lazy: async () => ({ Component: (await import('@/app/AppShell')).AppShell }),
        errorElement: <RouteError />,
        // A screen that throws shows the error inside the shell, not instead of the whole app.
        children: [{ errorElement: <RouteError />, children: appScreens }],
      },
    ],
  },
]

export const router = createBrowserRouter(routes)
