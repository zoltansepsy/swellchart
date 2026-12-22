import { Check, Copy, ExternalLink } from 'lucide-react'
import { useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useNow } from '@/hooks/useNow'

interface LinkCodePanelProps {
  deepLink: string
  command: string
  expiresAt: string | number
  botUsername: string
}

/** A one-time link code, shown while we wait for the chat. It is only in these props. */
export function LinkCodePanel({ deepLink, command, expiresAt, botUsername }: LinkCodePanelProps) {
  const now = useNow(1000)
  const input = useRef<HTMLInputElement>(null)
  const [copied, setCopied] = useState<'idle' | 'copied' | 'failed'>('idle')
  const left = Math.max(0, Math.ceil((new Date(expiresAt).getTime() - now) / 1000))
  const clock = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command)
      setCopied('copied')
    } catch {
      input.current?.select()
      setCopied('failed')
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <Button asChild className="h-10 self-start md:h-8">
        <a href={deepLink} target="_blank" rel="noreferrer">
          <ExternalLink aria-hidden /> Open Telegram
        </a>
      </Button>
      <label htmlFor="link-command" className="text-sm text-muted-foreground">
        or send this to @{botUsername}
      </label>
      <div className="flex gap-2">
        <Input
          id="link-command"
          ref={input}
          readOnly
          value={command}
          onFocus={(e) => e.target.select()}
          className="price h-10 md:h-8"
        />
        <Button type="button" variant="outline" className="h-10 md:h-8" onClick={() => void copy()}>
          {copied === 'copied' ? <Check aria-hidden /> : <Copy aria-hidden />}
          Copy
        </Button>
      </div>
      <p className="price text-xs text-muted-foreground">Expires in {clock}</p>
      <p role="status" aria-live="polite" className="text-sm text-muted-foreground">
        {copied === 'copied' && 'Copied. '}
        {copied === 'failed' && 'Press Ctrl+C (⌘C) to copy. '}
        Waiting for Telegram…
      </p>
    </div>
  )
}
