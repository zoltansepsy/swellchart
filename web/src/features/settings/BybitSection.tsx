import { Check, CircleDashed, Loader2, X, type LucideIcon } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode, type Ref } from 'react'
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
import { unreachable, useAccount, useDisconnect } from '@/features/account/queries'
import { StatusNote } from '@/features/account/StatusNote'
import { useMe } from '@/features/auth/me'
import { useNow } from '@/hooks/useNow'
import { useReturnFocus } from '@/hooks/useReturnFocus'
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
        ? "The server's address is missing, and every key must be bound to it. Set WORKER_OUTBOUND_IPS on the API to the fixed addresses from the README. The README explains it under Bybit account."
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
  const expires = c.key_expires_at
  const expired = expires !== null && Date.parse(expires) <= now
  const expiresIn = expires === null || expired ? null : daysUntil(expires, now)
  // With a new key needed there is nothing left to renew: the status says what to do.
  const warn = c.checked_at !== null && !c.needs_new_key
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
          <Row term="Key expiry">
            {expires === null
              ? 'No expiry date'
              : expired
                ? `expired on ${dayText(expires)}`
                : `${dayText(expires)}, ${inDays(expiresIn!)}`}
          </Row>
        )}
      </dl>
      {warn && expires !== null && (expired || expiresIn! <= 14) && (
        <Notice className="border-warning/60 bg-warning/10 text-foreground">
          {expired
            ? `Your key expired on ${dayText(expires)}.`
            : `Your key expires ${inDays(expiresIn!)}.`}{' '}
          Renew it at Bybit, or replace it here with a new one.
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
  const returnFocus = useReturnFocus(open)
  const done = useRef(false)
  // The button is disabled while it runs, which drops the focus: take it back after a failure.
  const confirmButton = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (disconnect.isError) confirmButton.current?.focus()
  }, [disconnect.isError])
  const confirm = async () => {
    try {
      await disconnect.mutateAsync()
      done.current = true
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
        <AlertDialogContent
          // Once disconnected the button is gone and the section takes the focus itself.
          onCloseAutoFocus={(e) => (done.current ? e.preventDefault() : returnFocus(e))}
        >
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
              ref={confirmButton}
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
  lost,
  statusRef,
  onSaved,
  onDisconnected,
}: {
  account: Account
  connection: Connection
  now: number
  isAdmin: boolean
  /** The server has stopped answering. */
  lost: boolean
  statusRef: Ref<HTMLDivElement>
  onSaved: () => void
  onDisconnected: () => void
}) {
  const [replacing, setReplacing] = useState(false)
  const replaceButton = useRef<HTMLButtonElement>(null)
  const cancelled = useRef(false)
  useEffect(() => {
    if (!replacing && cancelled.current) {
      cancelled.current = false
      replaceButton.current?.focus()
    }
  }, [replacing])
  const cancel = () => {
    cancelled.current = true
    setReplacing(false)
  }
  const ready = canTakeKey(account)
  const needsKey = connection.needs_new_key
  const formShown = needsKey || (replacing && ready)
  return (
    <>
      <div className="flex flex-col gap-4 rounded-lg border bg-card p-4">
        <StatusNote
          ref={statusRef}
          connection={connection}
          now={now}
          isAdmin={isAdmin}
          unreachable={lost}
        />
        <Details connection={connection} now={now} />
        <div className="flex flex-wrap gap-2">
          <Button asChild className="h-10 md:h-8">
            <Link to="/account">Open the account</Link>
          </Button>
          {!needsKey && ready && !replacing && (
            <Button
              ref={replaceButton}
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
            name={connection.label ?? undefined}
            onSaved={() => {
              setReplacing(false)
              onSaved()
            }}
            onCancel={needsKey ? undefined : cancel}
          />
        </>
      )}
    </>
  )
}

const SAID = {
  saved: 'Key saved.',
  disconnected: 'Disconnected. Delete the key at Bybit too.',
}

/** Settings › Bybit connection: connect your own read-only key, see its state, take it away. */
export function BybitSection() {
  const me = useMe()
  const query = useAccount()
  const now = useNow(30_000)
  const [done, setDone] = useState<keyof typeof SAID | null>(null)
  const isAdmin = me.data?.role === 'admin'

  // The control that had the focus is gone after a save or a disconnect: move it to the outcome,
  // once that is on the page.
  const line = useRef<HTMLParagraphElement>(null)
  const status = useRef<HTMLDivElement>(null)
  const focusDue = useRef(false)
  const connection = query.data?.connection
  // "Key saved." goes once the check it announced is over: it must not stand above a refusal.
  const [seen, setSeen] = useState(connection?.status)
  if (connection?.status !== seen) {
    setSeen(connection?.status)
    if (done === 'saved' && connection && connection.status !== 'checking') setDone(null)
  }
  useEffect(() => {
    if (!focusDue.current) return
    const target =
      done === 'saved'
        ? status.current
        : done === 'disconnected' && !connection
          ? line.current
          : null
    if (target) {
      focusDue.current = false
      target.focus()
    }
  })
  const finish = (what: keyof typeof SAID) => {
    focusDue.current = true
    setDone(what)
  }

  return (
    <div className="flex flex-col gap-4">
      {/* Always here, so that screen readers hear its text arrive. */}
      <p
        ref={line}
        role="status"
        tabIndex={-1}
        className={cn(
          'rounded-sm text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50',
          done === null && 'sr-only',
        )}
      >
        {done !== null && SAID[done]}
      </p>
      <QueryStates query={query} label="Bybit connection" skeleton={<SettingsSkeleton />}>
        {(account) => (
          <div className="flex flex-col gap-4">
            {account.connection ? (
              <Connected
                account={account}
                connection={account.connection}
                now={now}
                isAdmin={isAdmin}
                lost={unreachable(query)}
                statusRef={status}
                onSaved={() => finish('saved')}
                onDisconnected={() => finish('disconnected')}
              />
            ) : canTakeKey(account) ? (
              <>
                <p className="text-sm text-muted-foreground">
                  Connect your own Bybit account so Swellchart can show your equity, positions and
                  fills. The key can only read: Swellchart never places, changes or cancels an
                  order. Only you see your account.
                </p>
                <BybitKeySteps addresses={account.worker_ips} />
                <BybitKeyForm onSaved={() => finish('saved')} />
              </>
            ) : (
              <NotReady account={account} isAdmin={isAdmin} />
            )}
          </div>
        )}
      </QueryStates>
    </div>
  )
}
