import { Navigate, Outlet, useLocation } from 'react-router'

import { BusyScreen } from '@/components/BusyScreen'
import { Button } from '@/components/ui/button'
import { AuthCard } from '@/features/auth/AuthCard'
import { useMe } from '@/features/auth/me'
import { useAuth } from '@/features/auth/session'
import { SetPasswordScreen } from '@/features/auth/SetPasswordScreen'
import { ApiError } from '@/lib/api'
import { supabase } from '@/lib/supabase'

/**
 * Lets through a TOTP-verified session of a member who has set their own password. Anyone else
 * goes to sign-in, is told they have no access, or sets their password first.
 */
export function RequireAuth() {
  const { loading, session, verified } = useAuth()
  const location = useLocation()

  if (loading) return <BusyScreen />
  if (!session || !verified) {
    // The query is kept: an alert link is /plans?plan=<id>.
    const from = location.pathname + location.search
    return <Navigate to="/sign-in" replace state={{ from }} />
  }
  return <MemberGate />
}

export function MemberGate() {
  const me = useMe()

  if (me.isPending) return <BusyScreen />
  if (me.error instanceof ApiError && me.error.status === 401) {
    // The session ended on the server, for example after a reset by an admin.
    return (
      <AuthCard title="Signed out" description="Your session has ended. Sign in again.">
        <Button onClick={() => void supabase.auth.signOut()}>Sign in</Button>
      </AuthCard>
    )
  }
  if (me.error) {
    const noAccess = me.error instanceof ApiError && me.error.status === 403
    return (
      <AuthCard
        title={noAccess ? 'No access' : 'Swellchart is not reachable'}
        description={
          noAccess
            ? 'This account has no access to Swellchart. Ask the person who invited you.'
            : 'The API did not answer. Try again in a moment.'
        }
      >
        <div className="flex gap-2">
          {!noAccess && <Button onClick={() => void me.refetch()}>Try again</Button>}
          <Button variant="outline" onClick={() => void supabase.auth.signOut()}>
            Sign out
          </Button>
        </div>
      </AuthCard>
    )
  }
  if (me.data.must_change_password) return <SetPasswordScreen />
  return <Outlet />
}
