import { Check, Copy } from 'lucide-react'
import { useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

interface OneTimePasswordProps {
  /** Who it is for, e.g. "friend@example.com". */
  who: string
  password: string
  onDone: () => void
}

/** The one-time password, shown once. Never stored: it lives in this component's props. */
export function OneTimePassword({ who, password, onDone }: OneTimePasswordProps) {
  const input = useRef<HTMLInputElement>(null)
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(password)
      setState('copied')
    } catch {
      input.current?.select()
      setState('failed')
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <label htmlFor="one-time-password" className="text-sm font-medium">
        One-time password for {who}
      </label>
      <div className="flex gap-2">
        <Input
          id="one-time-password"
          ref={input}
          readOnly
          value={password}
          onFocus={(e) => e.target.select()}
          className="price h-10 md:h-8"
        />
        <Button type="button" variant="outline" className="h-10 md:h-8" onClick={() => void copy()}>
          {state === 'copied' ? <Check aria-hidden /> : <Copy aria-hidden />}
          Copy
        </Button>
      </div>
      <p role="status" aria-live="polite" className="min-h-5 text-xs text-muted-foreground">
        {state === 'copied' && 'Copied'}
        {state === 'failed' && 'Press Ctrl+C (⌘C) to copy'}
      </p>
      <p className="text-sm text-muted-foreground">
        Pass it on privately, not by email. It is shown only this once. At first sign-in they set up
        an authenticator app and choose their own password.
      </p>
      <Button type="button" onClick={onDone} className="self-end">
        Done
      </Button>
    </div>
  )
}
