import { Loader2 } from 'lucide-react'
import { useState } from 'react'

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
import { useMe } from '@/features/auth/me'
import { ApiError } from '@/lib/api'
import type { TelegramLink } from '@/lib/telegram'
import { errorMessage } from './messages'
import { Notice } from './Notice'
import { RecentAlerts } from './RecentAlerts'
import { SettingsSkeleton } from './SettingsSkeleton'
import { TelegramLinkFlow } from './TelegramLinkFlow'
import { useSendTestAlert, useTelegram, useUnlinkTelegram } from './telegramQueries'

const linkedOn = (iso: string) =>
  new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }).format(
    new Date(iso),
  )

function testStatus(error: unknown): string {
  if (error instanceof ApiError && error.status === 429) return 'You can send one test a minute.'
  if (error instanceof ApiError && error.status === 409) return 'Link a chat first.'
  return errorMessage(error)
}

function TestButton() {
  const test = useSendTestAlert()
  return (
    <div className="flex flex-col gap-1">
      <Button
        type="button"
        variant="outline"
        className="h-10 self-start md:h-8"
        disabled={test.isPending}
        onClick={() => test.mutate()}
      >
        {test.isPending && <Loader2 className="animate-spin" aria-hidden />}
        Send a test alert
      </Button>
      <p role="status" aria-live="polite" className="min-h-5 text-xs text-muted-foreground">
        {test.isSuccess && 'Sent. It arrives within a few seconds.'}
        {test.isError && testStatus(test.error)}
      </p>
    </div>
  )
}

function UnlinkButton() {
  const unlink = useUnlinkTelegram()
  const [open, setOpen] = useState(false)
  const confirm = async () => {
    try {
      await unlink.mutateAsync()
      setOpen(false)
    } catch {
      // Shown in the dialog below.
    }
  }
  return (
    <>
      <Button
        type="button"
        variant="destructive"
        className="h-10 self-start md:h-8"
        onClick={() => setOpen(true)}
      >
        Unlink
      </Button>
      <AlertDialog open={open} onOpenChange={(next) => !unlink.isPending && setOpen(next)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Unlink Telegram?</AlertDialogTitle>
            <AlertDialogDescription>
              Alerts stop until you link a chat again.
            </AlertDialogDescription>
          </AlertDialogHeader>
          {unlink.isError && (
            <p role="alert" className="text-sm text-destructive">
              {errorMessage(unlink.error)}
            </p>
          )}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={unlink.isPending}>Cancel</AlertDialogCancel>
            <Button
              variant="destructive"
              disabled={unlink.isPending}
              onClick={() => void confirm()}
            >
              {unlink.isPending && <Loader2 className="animate-spin" aria-hidden />}
              Unlink chat
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

function Linked({ link, botUsername }: { link: TelegramLink; botUsername: string }) {
  return (
    <>
      <div className="flex flex-col gap-3 rounded-lg border bg-card p-4">
        <p className="text-sm font-medium">
          Linked to {link.chat_label} · since {linkedOn(link.linked_at)}
        </p>
        {link.blocked ? (
          <>
            <Notice>
              Telegram refused the last alert: the bot is blocked or the chat was deleted. Unblock
              the bot in Telegram, or link again.
            </Notice>
            <TelegramLinkFlow botUsername={botUsername} label="Link again" />
          </>
        ) : (
          <TestButton />
        )}
        <UnlinkButton />
      </div>
      <RecentAlerts />
    </>
  )
}

/** Settings › Telegram: link your own chat to the one bot, and see your last alerts. */
export function TelegramSection() {
  const me = useMe()
  const query = useTelegram()
  return (
    <QueryStates query={query} label="Telegram" skeleton={<SettingsSkeleton />}>
      {({ bot_username: bot, link }) => (
        <div className="flex flex-col gap-4">
          {bot === null ? (
            <Notice>
              Telegram alerts are not set up yet.
              {me.data?.role === 'admin' &&
                ' Admin: set TELEGRAM_BOT_TOKEN on the worker and restart it.'}
            </Notice>
          ) : link === null ? (
            <section className="flex flex-col gap-3 rounded-lg border bg-card p-4">
              <p className="text-sm text-muted-foreground">
                Swellchart sends every alert through one Telegram bot, to your own chat. Only linked
                chats get alerts.
              </p>
              <TelegramLinkFlow botUsername={bot} label="Link Telegram" />
            </section>
          ) : (
            <Linked link={link} botUsername={bot} />
          )}
        </div>
      )}
    </QueryStates>
  )
}
