import { Check, Copy } from 'lucide-react'
import { useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

function AddressField({ addresses }: { addresses: string[] }) {
  const input = useRef<HTMLInputElement>(null)
  const [copied, setCopied] = useState<'idle' | 'copied' | 'failed'>('idle')
  // What Bybit's field takes.
  const value = addresses.join(',')

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value)
      setCopied('copied')
    } catch {
      input.current?.select()
      setCopied('failed')
    }
  }

  return (
    <div className="mt-1.5 flex flex-col gap-1">
      <label htmlFor="bybit-address" className="text-xs text-muted-foreground">
        {addresses.length === 1 ? 'Server address' : 'Server addresses'}
      </label>
      <div className="flex gap-2">
        <Input
          id="bybit-address"
          ref={input}
          readOnly
          value={value}
          onFocus={(e) => e.target.select()}
          className="price h-10 md:h-8"
        />
        <Button type="button" variant="outline" className="h-10 md:h-8" onClick={() => void copy()}>
          {copied === 'copied' ? <Check aria-hidden /> : <Copy aria-hidden />}
          Copy
        </Button>
      </div>
      <p role="status" aria-live="polite" className="min-h-5 text-xs text-muted-foreground">
        {copied === 'copied' && 'Copied.'}
        {copied === 'failed' && 'Press Ctrl+C (⌘C) to copy.'}
      </p>
    </div>
  )
}

/** How to make a key Swellchart accepts, with the addresses it has to be bound to. */
export function BybitKeySteps({ addresses }: { addresses: string[] }) {
  return (
    <section className="flex flex-col gap-2 rounded-lg border bg-card p-4">
      <h3 className="text-sm font-medium">Make the key at Bybit</h3>
      <ol className="flex list-decimal flex-col gap-1.5 pl-5 text-sm">
        <li>
          Sign in at bybit.com on a computer. Open the menu of your profile and choose API. Only
          bybit.com accounts can be connected, not accounts on Bybit's regional sites.
        </li>
        <li>
          Create a new key and choose <strong>System-generated API keys</strong>. Keep{' '}
          <strong>API Transaction</strong> as the API Key Usage, not “Connect to Third-Party
          Applications”.
        </li>
        <li>
          Choose <strong>Read-Only</strong>. Never use a key that can trade or withdraw.
        </li>
        <li>
          {addresses.length === 1
            ? 'Bind the key to this address:'
            : 'Bind the key to all of these addresses:'}
          <AddressField addresses={addresses} />
        </li>
        <li>
          Allow reading of <strong>orders and positions</strong> of the unified trading account, and
          nothing else.
        </li>
        <li>Create the key. Bybit shows the secret only once, so paste both below right away.</li>
      </ol>
      <p className="text-xs text-muted-foreground">Bybit's own wording may differ a little.</p>
    </section>
  )
}
