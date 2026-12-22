import { UserPlus, Users } from 'lucide-react'
import { useState } from 'react'

import { EmptyState } from '@/components/EmptyState'
import { QueryStates } from '@/components/QueryStates'
import { Button } from '@/components/ui/button'
import { useMe } from '@/features/auth/me'
import type { Member } from '@/lib/members'
import { InviteDialog } from './InviteDialog'
import { memberName } from './memberName'
import { RemoveDialog, ResetDialog } from './MemberDialogs'
import { useMembers } from './queries'
import { SettingsSkeleton } from './SettingsSkeleton'

function RoleBadge({ role }: { role: Member['role'] }) {
  return (
    <span className="rounded-md border px-1.5 text-xs text-muted-foreground">
      {role === 'admin' ? 'Admin' : 'Trader'}
    </span>
  )
}

type Action = { kind: 'reset' | 'remove'; member: Member }

/** Invite, reset sign-in and remove traders (admin). Admins have no actions here. */
export function MembersSection() {
  const me = useMe()
  const query = useMembers()
  const [inviting, setInviting] = useState(false)
  const [action, setAction] = useState<Action | null>(null)
  return (
    <div className="flex flex-col gap-4">
      <Button className="h-10 self-start md:h-8" onClick={() => setInviting(true)}>
        <UserPlus aria-hidden /> Invite member
      </Button>
      <QueryStates
        query={query}
        label="members"
        skeleton={<SettingsSkeleton />}
        empty={<EmptyState icon={Users} title="No members" />}
      >
        {(members) => (
          <ul className="divide-y overflow-hidden rounded-lg border bg-card">
            {members.map((m) => {
              const own = m.user_id === me.data?.user_id
              return (
                <li
                  key={m.user_id}
                  className="flex flex-col gap-2 px-4 py-3 md:flex-row md:items-center md:justify-between"
                >
                  <div className="flex min-w-0 flex-col gap-0.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-medium">{memberName(m)}</span>
                      <RoleBadge role={m.role} />
                      {own && <span className="text-xs text-muted-foreground">You</span>}
                    </div>
                    {m.display_name && m.email && (
                      <span className="text-xs break-all text-muted-foreground">{m.email}</span>
                    )}
                    {m.must_change_password && (
                      <span className="text-xs text-muted-foreground">
                        Waiting for first sign-in
                      </span>
                    )}
                  </div>
                  {m.role === 'trader' && !own && (
                    <div className="flex gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        aria-label={`Reset sign-in for ${memberName(m)}`}
                        onClick={() => setAction({ kind: 'reset', member: m })}
                      >
                        Reset sign-in
                      </Button>
                      <Button
                        variant="destructive"
                        size="sm"
                        aria-label={`Remove ${memberName(m)}`}
                        onClick={() => setAction({ kind: 'remove', member: m })}
                      >
                        Remove
                      </Button>
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </QueryStates>
      <p className="text-xs text-muted-foreground">
        Admins, you included, are reset or removed with the swellchart-admin command.
      </p>
      <InviteDialog open={inviting} onOpenChange={setInviting} />
      {action?.kind === 'reset' && (
        <ResetDialog member={action.member} onClose={() => setAction(null)} />
      )}
      {action?.kind === 'remove' && (
        <RemoveDialog member={action.member} onClose={() => setAction(null)} />
      )}
    </div>
  )
}
