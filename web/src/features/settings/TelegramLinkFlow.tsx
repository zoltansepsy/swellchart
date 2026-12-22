import { Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useNow } from '@/hooks/useNow'
import { LinkCodePanel } from './LinkCodePanel'
import { errorMessage } from './messages'
import { useLinkCode, useTelegram } from './telegramQueries'

/** Ask for a code, then wait for the chat to appear. The parent unmounts it once it has. */
export function TelegramLinkFlow({ botUsername, label }: { botUsername: string; label: string }) {
  const request = useLinkCode()
  const now = useNow(1000)
  const code = request.data
  const expired = code !== undefined && now >= new Date(code.expires_at).getTime()
  // Poll while a live code is shown.
  useTelegram(code !== undefined && !expired)

  if (code && !expired)
    return (
      <LinkCodePanel
        deepLink={code.deep_link}
        command={code.command}
        expiresAt={code.expires_at}
        botUsername={botUsername}
      />
    )
  return (
    <div className="flex flex-col items-start gap-2">
      {expired && <p className="text-sm text-muted-foreground">This code expired.</p>}
      {request.isError && (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(request.error)}
        </p>
      )}
      <Button
        type="button"
        className="h-10 md:h-8"
        disabled={request.isPending}
        onClick={() => request.mutate()}
      >
        {request.isPending && <Loader2 className="animate-spin" aria-hidden />}
        {expired ? 'Get a new code' : label}
      </Button>
    </div>
  )
}
