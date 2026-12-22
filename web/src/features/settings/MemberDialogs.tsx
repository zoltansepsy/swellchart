import { Loader2 } from 'lucide-react'

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import type { Member } from '@/lib/members'
import { errorMessage } from './messages'
import { memberName } from './memberName'
import { OneTimePassword } from './OneTimePassword'
import { useRemoveMember, useResetSignIn } from './queries'

/** Confirms, resets a member's sign-in, then shows the new one-time password until Done. */
export function ResetDialog({ member, onClose }: { member: Member; onClose: () => void }) {
  const reset = useResetSignIn()
  const password = reset.isSuccess ? reset.data.temporary_password : null
  // Closing while the request runs would drop the one-time password it is about to return.
  const locked = reset.isPending || password !== null
  const close = () => {
    reset.reset()
    onClose()
  }
  return (
    <AlertDialog open onOpenChange={(open) => !open && !locked && close()}>
      <AlertDialogContent onEscapeKeyDown={(e) => locked && e.preventDefault()}>
        {password ? (
          <>
            <AlertDialogHeader>
              <AlertDialogTitle>New one-time password</AlertDialogTitle>
              <AlertDialogDescription>
                {memberName(member)} can sign in with it once, then sets their own.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <OneTimePassword who={memberName(member)} password={password} onDone={close} />
          </>
        ) : (
          <>
            <AlertDialogHeader>
              <AlertDialogTitle>Reset sign-in for {memberName(member)}?</AlertDialogTitle>
              <AlertDialogDescription>
                They are signed out everywhere, their authenticator is removed and their password
                stops working. Their data is kept. You get a new one-time password to pass on; it
                would let you sign in as them until they replace it.
              </AlertDialogDescription>
            </AlertDialogHeader>
            {reset.isError && (
              <p role="alert" className="text-sm text-destructive">
                {errorMessage(reset.error)}
              </p>
            )}
            <AlertDialogFooter>
              <AlertDialogCancel disabled={reset.isPending}>Cancel</AlertDialogCancel>
              <Button onClick={() => reset.mutate(member.user_id)} disabled={reset.isPending}>
                {reset.isPending && <Loader2 className="animate-spin" aria-hidden />}
                Reset sign-in
              </Button>
            </AlertDialogFooter>
          </>
        )}
      </AlertDialogContent>
    </AlertDialog>
  )
}

/** Confirms and removes a member and all of their personal data. */
export function RemoveDialog({ member, onClose }: { member: Member; onClose: () => void }) {
  const remove = useRemoveMember()
  const confirm = async () => {
    try {
      await remove.mutateAsync(member.user_id)
      onClose()
    } catch {
      // Shown in the dialog below.
    }
  }
  return (
    <AlertDialog open onOpenChange={(open) => !open && !remove.isPending && onClose()}>
      <AlertDialogContent onEscapeKeyDown={(e) => remove.isPending && e.preventDefault()}>
        <AlertDialogHeader>
          <AlertDialogTitle>Remove {memberName(member)}?</AlertDialogTitle>
          <AlertDialogDescription>
            This deletes their account and all of their personal data: settings, plans, journal and
            alerts. It cannot be undone.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {remove.isError && (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(remove.error)}
          </p>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={remove.isPending}>Cancel</AlertDialogCancel>
          <Button variant="destructive" onClick={() => void confirm()} disabled={remove.isPending}>
            {remove.isPending && <Loader2 className="animate-spin" aria-hidden />}
            Remove member
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
