import { LogOut } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useMe } from '@/features/auth/me'
import { supabase } from '@/lib/supabase'

export function AccountSection() {
  const me = useMe()
  const member = me.data
  return (
    <div className="flex flex-col gap-4">
      <section
        aria-label="Signed in as"
        className="flex flex-col gap-3 rounded-lg border bg-card p-4"
      >
        <dl className="grid grid-cols-[6rem_1fr] gap-x-4 gap-y-2 text-sm">
          <dt className="text-muted-foreground">Name</dt>
          <dd>{member?.display_name ?? '—'}</dd>
          <dt className="text-muted-foreground">Email</dt>
          <dd className="break-all">{member?.email ?? '—'}</dd>
          <dt className="text-muted-foreground">Role</dt>
          <dd>{member?.role === 'admin' ? 'Admin' : 'Trader'}</dd>
        </dl>
        <Button
          variant="outline"
          className="self-start"
          onClick={() => void supabase.auth.signOut()}
        >
          <LogOut aria-hidden /> Sign out
        </Button>
      </section>
      <section
        aria-labelledby="privacy"
        className="flex flex-col gap-2 rounded-lg border bg-card p-4"
      >
        <h3 id="privacy" className="text-sm font-medium">
          Privacy
        </h3>
        <p className="text-sm text-muted-foreground">
          Your settings, plans, journal and alerts are yours: other members never see them. The
          owner runs the database and its backups, so can technically see everything.
        </p>
        <p className="text-sm text-muted-foreground">
          If an admin resets your sign-in, they receive a password that would let them sign in as
          you; you would notice, because you are signed out and your password stops working.
        </p>
        <p className="text-sm text-muted-foreground">
          Lost your password or authenticator? Ask an admin to reset your sign-in.
        </p>
      </section>
    </div>
  )
}
