import type { Session } from '@supabase/supabase-js'
import { useEffect, useState } from 'react'

import { supabase } from '@/lib/supabase'

export interface AuthState {
  loading: boolean
  session: Session | null
  /** True once the session is TOTP-verified (aal2), which the API requires. */
  verified: boolean
}

async function readState(session: Session | null): Promise<AuthState> {
  if (!session) return { loading: false, session: null, verified: false }
  const { data } = await supabase.auth.mfa.getAuthenticatorAssuranceLevel()
  return { loading: false, session, verified: data?.currentLevel === 'aal2' }
}

export function useAuth(): AuthState {
  const [state, setState] = useState<AuthState>({
    loading: true,
    session: null,
    verified: false,
  })

  useEffect(() => {
    let active = true
    const update = (session: Session | null) => {
      void readState(session).then((next) => {
        if (active) setState(next)
      })
    }
    void supabase.auth.getSession().then(({ data }) => update(data.session))
    const { data } = supabase.auth.onAuthStateChange((_event, session) => update(session))
    return () => {
      active = false
      data.subscription.unsubscribe()
    }
  }, [])

  return state
}
