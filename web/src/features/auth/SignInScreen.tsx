import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { InputOTP, InputOTPGroup, InputOTPSlot } from '@/components/ui/input-otp'
import { Label } from '@/components/ui/label'
import { AuthCard } from '@/features/auth/AuthCard'
import { supabase } from '@/lib/supabase'

type Step =
  | { kind: 'password' }
  | { kind: 'verify'; factorId: string }
  | { kind: 'enroll'; factorId: string; qrCode: string; secret: string }

/**
 * Email and password, then a TOTP code (spec: API; Users and access). Sign-ups are disabled in
 * Supabase: an admin creates each account. On a user's first sign-in, when no authenticator is
 * enrolled yet, this screen enrolls one; replacing the one-time password comes next.
 */
export function SignInScreen() {
  const navigate = useNavigate()
  const location = useLocation()
  const [step, setStep] = useState<Step>({ kind: 'password' })
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const from = (location.state as { from?: string } | null)?.from ?? '/chart'

  // Picks up a password-signed session that still needs its TOTP step, for example after reload.
  // The ref keeps React's development double-mount from enrolling two authenticators.
  const resumed = useRef(false)
  useEffect(() => {
    if (resumed.current) return
    resumed.current = true
    void supabase.auth.getSession().then(({ data }) => {
      if (data.session) void run(continueAfterPassword)
    })
    // Runs once on mount; the handlers it calls read only stable values.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function continueAfterPassword() {
    const { data: aal, error: aalError } = await supabase.auth.mfa.getAuthenticatorAssuranceLevel()
    if (aalError) throw aalError
    if (aal.currentLevel === 'aal2') {
      navigate(from, { replace: true })
      return
    }
    const { data: factors, error: listError } = await supabase.auth.mfa.listFactors()
    if (listError) throw listError
    const verified = factors.totp[0]
    if (verified) {
      setStep({ kind: 'verify', factorId: verified.id })
      return
    }
    // Clear any half-finished enrollment before starting a new one.
    for (const factor of factors.all.filter((f) => f.status === 'unverified')) {
      await supabase.auth.mfa.unenroll({ factorId: factor.id })
    }
    const { data: enrolled, error: enrollError } = await supabase.auth.mfa.enroll({
      factorType: 'totp',
      friendlyName: 'Swellchart',
    })
    if (enrollError) throw enrollError
    setStep({
      kind: 'enroll',
      factorId: enrolled.id,
      qrCode: enrolled.totp.qr_code,
      secret: enrolled.totp.secret,
    })
  }

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Sign-in failed')
    } finally {
      setBusy(false)
    }
  }

  function onPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    void run(async () => {
      const { error: signInError } = await supabase.auth.signInWithPassword({
        email: String(form.get('email')),
        password: String(form.get('password')),
      })
      if (signInError) throw signInError
      await continueAfterPassword()
    })
  }

  function onCode(code: string) {
    if (step.kind === 'password' || code.length !== 6) return
    void run(async () => {
      const { error: verifyError } = await supabase.auth.mfa.challengeAndVerify({
        factorId: step.factorId,
        code,
      })
      if (verifyError) throw verifyError
      navigate(from, { replace: true })
    })
  }

  const description = {
    password: 'Sign in to continue.',
    verify: 'Enter the 6-digit code from your authenticator app.',
    enroll: 'Scan this code with an authenticator app, then enter the 6-digit code it shows.',
  }[step.kind]

  return (
    <AuthCard title="Swellchart" description={description} error={error}>
      {step.kind === 'password' && (
        <form className="flex flex-col gap-4" onSubmit={onPassword}>
          <div className="flex flex-col gap-2">
            <Label htmlFor="email">Email</Label>
            <Input id="email" name="email" type="email" autoComplete="username" required />
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="password">Password</Label>
            <Input
              id="password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
            />
          </div>
          <Button type="submit" disabled={busy}>
            Continue
          </Button>
        </form>
      )}

      {step.kind !== 'password' && (
        <div className="flex flex-col items-center gap-4">
          {step.kind === 'enroll' && (
            <>
              <img
                src={step.qrCode}
                alt="QR code for your authenticator app"
                className="size-44 rounded-md bg-white p-2"
              />
              <p className="price text-center text-xs break-all text-muted-foreground">
                {step.secret}
              </p>
            </>
          )}
          <InputOTP
            maxLength={6}
            inputMode="numeric"
            autoFocus
            disabled={busy}
            onComplete={onCode}
            aria-label="6-digit code"
          >
            <InputOTPGroup>
              {[0, 1, 2, 3, 4, 5].map((i) => (
                <InputOTPSlot key={i} index={i} />
              ))}
            </InputOTPGroup>
          </InputOTP>
        </div>
      )}
    </AuthCard>
  )
}
