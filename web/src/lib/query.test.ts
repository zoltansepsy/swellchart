import type { AuthChangeEvent, Session } from '@supabase/supabase-js'
import { QueryClient } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { clearCacheOnUserChange } from '@/lib/query'
import { supabase } from '@/lib/supabase'

type Listener = (event: AuthChangeEvent, session: Session | null) => void

function sessionOf(userId: string) {
  return { user: { id: userId } } as Session
}

describe('clearCacheOnUserChange', () => {
  afterEach(() => vi.restoreAllMocks())

  it('drops cached data when another user, or nobody, is signed in', () => {
    let listener: Listener = () => {}
    const unsubscribe = vi.fn()
    vi.spyOn(supabase.auth, 'onAuthStateChange').mockImplementation((callback) => {
      listener = callback as Listener
      return { data: { subscription: { id: 'x', callback, unsubscribe } } } as never
    })
    const client = new QueryClient()
    const cached = () => client.getQueryData(['plans'])
    const onUserChange = vi.fn()
    const stop = clearCacheOnUserChange(client, onUserChange)

    listener('INITIAL_SESSION', sessionOf('a'))
    client.setQueryData(['plans'], ['plan of a'])
    listener('TOKEN_REFRESHED', sessionOf('a'))
    listener('MFA_CHALLENGE_VERIFIED', sessionOf('a'))
    expect(cached()).toEqual(['plan of a'])
    expect(onUserChange).not.toHaveBeenCalled()

    listener('SIGNED_OUT', null)
    expect(cached()).toBeUndefined()
    expect(onUserChange).toHaveBeenCalledTimes(1)

    client.setQueryData(['plans'], ['stale'])
    listener('SIGNED_IN', sessionOf('b'))
    expect(cached()).toBeUndefined()
    expect(onUserChange).toHaveBeenCalledTimes(2)

    stop()
    expect(unsubscribe).toHaveBeenCalled()
  })
})
