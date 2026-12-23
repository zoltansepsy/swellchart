import { Check, CircleDashed, Loader2, X, type LucideIcon } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'

import { QueryStates } from '@/components/QueryStates'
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
import { ageText, dateTimeText, dayText, daysUntil, inDays } from '@/features/account/format'
import { useAccount, useDisconnect } from '@/features/account/queries'
import { StatusNote } from '@/features/account/StatusNote'
import { useMe } from '@/features/auth/me'
import { useNow } from '@/hooks/useNow'
import type { Account, Connection, KeyChecks } from '@/lib/account'
import { cn } from '@/lib/utils'
import { BybitKeyForm } from './BybitKeyForm'
import { BybitKeySteps } from './BybitKeySteps'
import { errorMessage } from './messages'
import { Notice } from './Notice'
import { SettingsSkeleton } from './SettingsSkeleton'

/** A key can be taken once the server can seal it and knows the address to bind it to. */
const canTakeKey = (account: Account) => account.available && account.worker_ips.length > 0

function NotReady({ account, isAdmin }: { account: Account; isAdmin: boolean }) {
  if (!account.available) {
    return (
      <Notice>
        {isAdmin
          ? 'Connecting a Bybit account is not set up yet. Set BYBIT_KEY_SEAL_PUBLIC_KEY and WORKER_OUTBOUND_IPS on the API, and BYBIT_KEY_SEAL_PRIVATE_KEY on the worker. The README explains it under Bybit account.'
          : 'Connecting a Bybit account is not set up yet. An admin has to finish it on the server first.'}
      </Notice>
    )
  }
  return (
    <Notice>
      {isAdmin
        ? "The server's address is missing, and every key must be bound to it. Set WORKER_OUTBOUND_IPS on the API to the worker's addresses. The README explains it under Bybit account."
        : "The server's address is not known yet, and your key must be bound to it. Do not make the key yet: an admin has to add the address first."}
    </Notice>
  )
}

const CHECKS: [keyof KeyChecks, string][] = [
  ['read_only', 'Can only read'],
  ['no_withdraw', 'Cannot withdraw'],
  ['personal_key', "Your own key, not another app's"],
  ['ip_bound', 'Bound to an address'],
  ['unified', 'Unified trading account'],
]

function CheckLine({ label, passed }: { label: string; passed: boolean | null }) {
  const [Icon, word, color]: [LucideIcon, string, string] =
    passed === null
      ? [CircleDashed, 'Not checked yet', 'text-muted-foreground']
      : passed
        ? [Check, 'Passed', 'text-primary']
        : [X, 'Failed', 'text-destructive']
  return (
    <li className="flex items-center justify-between gap-3">
      <span className="flex items-center gap-2">
        <Icon className={cn('size-4 shrink-0', color)} aria-hidden />
        {label}
      </span>
      <span className="text-muted-foreground">{word}</span>
    </li>
  )
}

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="text-muted-foreground">{term}</dt>
      <dd className="min-w-0 text-right break-words">{children}</dd>
    </div>
  )
}

function Age({ iso, now }: { iso: string | null; now: number }) {
  if (iso === null) return 'Not yet'
  return (
    <time dateTime={iso} title={dateTimeText(iso)}>
      {ageText(iso, now)}
    </time>
  )
}

function Details({ connection: c, now }: { connection: Connection; now: number }) {
  const expiresIn = c.key_expires_at === null ? null : daysUntil(c.key_expires_at, now)
  return (
    <>
      <dl className="flex flex-col gap-1.5 text-sm">
        {c.label && <Row term="Name">{c.label}</Row>}
        <Row term="Key saved">{dateTimeText(c.key_saved_at)}</Row>
        <Row term="Last check">
          <Age iso={c.checked_at} now={now} />
        </Row>
        <Row term="Last full sync">
          <Age iso={c.last_sync_at} now={now} />
        </Row>
        {c.checked_at !== null && (
          <Row term="Key expires">
            {c.key_expires_at === null
              ? 'No expiry date'
              : `${dayText(c.key_expires_at)}, ${inDays(expiresIn!)}`}
          </Row>
        )}
      </dl>
      {c.checked_at !== null && expiresIn !== null && expiresIn <= 14 && (
        <Notice className="border-warning/60 bg-warning/10 text-foreground">
          Your key expires {inDays(expiresIn)}. Renew it at Bybit, or replace it here with a new
          one.
        </Notice>
      )}
      <div className="flex flex-col gap-1.5">
        <h3 className="text-sm font-medium">Key checks</h3>
        <ul className="flex flex-col gap-1 text-sm">
          {CHECKS.map(([key, label]) => (
            <CheckLine key={key} label={label} passed={c.checks[key]} />
          ))}
        </ul>
      </div>
    </>
  )
}

function DisconnectButton({ onDisconnected }: { onDisconnected: () => void }) {
  const disconnect = useDisconnect()
  const [open, setOpen] = useState(false)
  const confirm = async () => {
    try {
      await disconnect.mutateAsync()
      setOpen(false)
      onDisconnected()
    } catch {
      // Shown in the dialog below.
    }
  }
  return (
    <>
      <Button
        type="button"
        variant="destructive"
        className="h-10 md:h-8"
        onClick={() => {
          disconnect.reset()
          setOpen(true)
        }}
      >
        Disconnect
      </Button>
      <AlertDialog open={open} onOpenChange={(next) => !disconnect.isPending && setOpen(next)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Disconnect Bybit?</AlertDialogTitle>
            <AlertDialogDescription>
              Swellchart deletes your key and everything it read from your account: equity,
              positions and fills. Your journal and the alerts already sent stay. The key still
              works at Bybit until you delete it there.
            </AlertDialogDescription>
          </AlertDialogHeader>
          {disconnect.isError && (
            <p role="alert" className="text-sm text-destructive">
              {errorMessage(disconnect.error)}
            </p>
          )}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={disconnect.isPending}>Cancel</AlertDialogCancel>
            <Button
              variant="destructive"
              disabled={disconnect.isPending}
              onClick={() => void confirm()}
            >
              {disconnect.isPending && <Loader2 className="animate-spin" aria-hidden />}
              Disconnect
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

function Connected({
  account,
  connection,
  now,
  isAdmin,
  onDisconnected,
}: {
  account: Account
  connection: Connection
  now: number
  isAdmin: boolean
  onDisconnected: () => void
}) {
  const [replacing, setReplacing] = useState(false)
  const ready = canTakeKey(account)
  const needsKey = connection.needs_new_key
  const formShown = needsKey || (replacing && ready)
  return (
    <>
      <div className="flex flex-col gap-4 rounded-lg border bg-card p-4">
        <StatusNote connection={connection} now={now} isAdmin={isAdmin} />
        <Details connection={connection} now={now} />
        <div className="flex flex-wrap gap-2">
          <Button asChild className="h-10 md:h-8">
            <Link to="/account">Open the account</Link>
          </Button>
          {!needsKey && ready && !replacing && (
            <Button
              type="button"
              variant="outline"
              className="h-10 md:h-8"
              onClick={() => setReplacing(true)}
            >
              Replace key
            </Button>
          )}
          <DisconnectButton onDisconnected={onDisconnected} />
        </div>
      </div>
      {formShown && !ready && <NotReady account={account} isAdmin={isAdmin} />}
      {formShown && ready && (
        <>
          {!needsKey && (
            <p className="text-sm text-muted-foreground">
              The new key takes the place of the old one as soon as you save it. Then delete the old
              key at Bybit.
            </p>
          )}
          <BybitKeySteps addresses={account.worker_ips} />
          <BybitKeyForm
            onSaved={() => setReplacing(false)}
            onCancel={needsKey ? undefined : () => setReplacing(false)}
          />
        </>
      )}
    </>
  )
}

/** Settings › Bybit connection: connect your own read-only key, see its state, take it away. */
export function BybitSection() {
  const me = useMe()
  const query = useAccount()
  const now = useNow(30_000)
  const [disconnected, setDisconnected] = useState(false)
  const isAdmin = me.data?.role === 'admin'
  return (
    <QueryStates query={query} label="Bybit connection" skeleton={<SettingsSkeleton />}>
      {(account) => (
        <div className="flex flex-col gap-4">
          {account.connection ? (
            <Connected
              account={account}
              connection={account.connection}
              now={now}
              isAdmin={isAdmin}
              onDisconnected={() => setDisconnected(true)}
            />
          ) : (
            <>
              {disconnected && (
                <p role="status" className="text-sm">
                  Disconnected. Delete the key at Bybit too.
                </p>
              )}
              {canTakeKey(account) ? (
                <>
                  <p className="text-sm text-muted-foreground">
                    Connect your own Bybit account so Swellchart can show your equity, positions and
                    fills. The key can only read: Swellchart never places, changes or cancels an
                    order. Only you see your account.
                  </p>
                  <BybitKeySteps addresses={account.worker_ips} />
                  <BybitKeyForm onSaved={() => setDisconnected(false)} />
                </>
              ) : (
                <NotReady account={account} isAdmin={isAdmin} />
              )}
            </>
          )}
        </div>
      )}
    </QueryStates>
  )
}
