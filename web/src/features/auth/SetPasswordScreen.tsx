import { useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { AuthCard } from '@/features/auth/AuthCard'
import { meQueryKey } from '@/features/auth/me'
import { api } from '@/lib/api'
import { supabase } from '@/lib/supabase'

/** Matches minimum_password_length in supabase/config.jsonc. */
export const MIN_PASSWORD_LENGTH = 12

/**
 * First sign-in, after TOTP: the user replaces the one-time password their admin gave them. The
 * API answers nothing but /me until this is done (spec: Users and access).
 */
export function SetPasswordScreen() {
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const password = String(form.get('password'))
    if (password.length < MIN_PASSWORD_LENGTH) {
      setError(`Use at least ${MIN_PASSWORD_LENGTH} characters.`)
      return
    }
    if (password !== String(form.get('confirm'))) {
      setError('The two passwords do not match.')
      return
    }
    setBusy(true)
    setError(null)
    void (async () => {
      try {
        const { error: updateError } = await supabase.auth.updateUser({ password })
        // `same_password` means an earlier attempt already saved this password and only the
        // confirmation below failed. The API checks for itself that the password changed.
        if (updateError && updateError.code !== 'same_password') throw updateError
        await api('/me/password-changed', { method: 'POST' })
        await queryClient.invalidateQueries({ queryKey: meQueryKey })
      } catch (e) {
        setError(e instanceof Error ? e.message : 'Could not set the password')
      } finally {
        setBusy(false)
      }
    })()
  }

  return (
    <AuthCard
      title="Choose your password"
      description="Replace the one-time password you were given. You will use this one from now on."
      error={error}
    >
      <form className="flex flex-col gap-4" onSubmit={onSubmit}>
        <div className="flex flex-col gap-2">
          <Label htmlFor="password">New password</Label>
          <Input
            id="password"
            name="password"
            type="password"
            autoComplete="new-password"
            minLength={MIN_PASSWORD_LENGTH}
            required
          />
          <p className="text-xs text-muted-foreground">
            At least {MIN_PASSWORD_LENGTH} characters.
          </p>
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="confirm">Repeat it</Label>
          <Input id="confirm" name="confirm" type="password" autoComplete="new-password" required />
        </div>
        <Button type="submit" disabled={busy}>
          Save password
        </Button>
      </form>
    </AuthCard>
  )
}
