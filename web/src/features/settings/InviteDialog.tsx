import { Loader2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import type { MemberRole } from '@/lib/members'
import { validationIssues } from '@/lib/settings'
import { SegmentedInput } from './form/controls/choices'
import { errorMessage } from './messages'
import { OneTimePassword } from './OneTimePassword'
import { useInvite } from './queries'

/** Invite a member. After creating, the dialog shows the one-time password and closes only with Done. */
export function InviteDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const invite = useInvite()
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [role, setRole] = useState<MemberRole>('trader')

  const created = invite.isSuccess ? invite.data : null
  const emailIssue = validationIssues(invite.error)?.some((i) => i.loc.includes('email'))
  const alert = invite.isError && !emailIssue ? errorMessage(invite.error) : null

  // Closing while the request runs would drop the one-time password it is about to return.
  const locked = invite.isPending || created !== null

  const close = () => {
    onOpenChange(false)
    invite.reset()
    setEmail('')
    setName('')
    setRole('trader')
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    invite.mutate({ email: email.trim(), role, display_name: name.trim() || null })
  }

  return (
    <Dialog open={open} onOpenChange={(next) => (next ? onOpenChange(true) : !locked && close())}>
      <DialogContent
        showCloseButton={!locked}
        onEscapeKeyDown={(e) => locked && e.preventDefault()}
        onInteractOutside={(e) => locked && e.preventDefault()}
      >
        <DialogHeader>
          <DialogTitle>{created ? 'Invitation created' : 'Invite member'}</DialogTitle>
          <DialogDescription>
            {created
              ? 'Give them this password so they can sign in the first time.'
              : 'They sign in with a one-time password, then set up an authenticator app and choose their own password.'}
          </DialogDescription>
        </DialogHeader>
        {created ? (
          <OneTimePassword
            who={created.email ?? email}
            password={created.temporary_password}
            onDone={close}
          />
        ) : (
          <form noValidate onSubmit={submit} className="flex flex-col gap-3">
            {alert && (
              <p role="alert" className="text-sm text-destructive">
                {alert}
              </p>
            )}
            <div className="flex flex-col gap-1.5">
              <label htmlFor="invite-email" className="text-sm font-medium">
                Email
              </label>
              <Input
                id="invite-email"
                type="email"
                required
                autoComplete="off"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                aria-invalid={emailIssue || undefined}
                aria-describedby={emailIssue ? 'invite-email-error' : undefined}
                className="h-10 md:h-8"
              />
              {emailIssue && (
                <p id="invite-email-error" className="text-xs text-destructive">
                  Enter a valid email address
                </p>
              )}
            </div>
            <div className="flex flex-col gap-1.5">
              <label htmlFor="invite-name" className="text-sm font-medium">
                Name <span className="font-normal text-muted-foreground">(optional)</span>
              </label>
              <Input
                id="invite-name"
                autoComplete="off"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="h-10 md:h-8"
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <span id="invite-role" className="text-sm font-medium">
                Role
              </span>
              <SegmentedInput
                label="Role"
                options={[
                  { value: 'trader', label: 'Trader' },
                  { value: 'admin', label: 'Admin' },
                ]}
                value={role}
                onChange={(next) => setRole(next === 'admin' ? 'admin' : 'trader')}
              />
              {role === 'admin' && (
                <p className="text-xs text-muted-foreground">
                  An admin changes the shared settings and manages members. Admins can only be reset
                  or removed from the command line.
                </p>
              )}
            </div>
            <Button type="submit" disabled={invite.isPending} className="self-end">
              {invite.isPending && <Loader2 className="animate-spin" aria-hidden />}
              Create invitation
            </Button>
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}
