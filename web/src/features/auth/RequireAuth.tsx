import { Navigate, Outlet, useLocation } from 'react-router'

import { useAuth } from '@/features/auth/session'

/** Lets only a TOTP-verified owner session through; everything else goes to sign-in. */
export function RequireAuth() {
  const { loading, session, verified } = useAuth()
  const location = useLocation()

  if (loading) return <div className="h-dvh bg-background" aria-busy="true" />
  if (!session || !verified) {
    return <Navigate to="/sign-in" replace state={{ from: location.pathname }} />
  }
  return <Outlet />
}
