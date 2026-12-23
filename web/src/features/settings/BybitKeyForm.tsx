import { Loader2 } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent, type ReactNode, type Ref } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useSaveKey } from '@/features/account/queries'
import { errorMessage } from './messages'

// As API_KEY_PATTERN and API_SECRET_PATTERN in backend/src/swellchart/account/seal.py.
const KEY = /^[A-Za-z0-9]{10,64}$/
const LETTERS_AND_NUMBERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'
// Not a RegExp: the browser keeps the text of the last match, and this one is not to be kept.
const isSecret = (value: string) =>
  value.length >= 20 &&
  value.length <= 128 &&
  [...value].every((c) => LETTERS_AND_NUMBERS.includes(c))

/** Keeps password managers, autocorrect and spelling services away from the fields. */
const PRIVATE_INPUT = {
  autoComplete: 'off',
  autoCapitalize: 'off',
  autoCorrect: 'off',
  spellCheck: false,
  'data-1p-ignore': true,
  'data-lpignore': 'true',
  'data-bwignore': true,
} as const

/**
 * Uncontrolled and without a `name`: no React state ever holds a value, and nothing can end up in a
 * URL.
 */
function Field({
  id,
  label,
  help,
  problem,
  ref,
  className,
  maxLength,
  defaultValue,
}: {
  id: string
  label: string
  help?: ReactNode
  problem?: string | null
  ref: Ref<HTMLInputElement>
  className?: string
  maxLength?: number
  defaultValue?: string
}) {
  const described = [help ? `${id}-help` : null, problem ? `${id}-problem` : null]
    .filter(Boolean)
    .join(' ')
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      <Input
        {...PRIVATE_INPUT}
        id={id}
        ref={ref}
        type="text"
        maxLength={maxLength}
        defaultValue={defaultValue}
        className={`h-10 md:h-8 ${className ?? ''}`}
        aria-invalid={problem ? true : undefined}
        aria-describedby={described || undefined}
      />
      {help && (
        <p id={`${id}-help`} className="text-xs text-muted-foreground">
          {help}
        </p>
      )}
      {problem && (
        <p id={`${id}-problem`} role="alert" className="text-sm text-destructive">
          {problem}
        </p>
      )}
    </div>
  )
}

/**
 * Sends the key and secret once. The secret leaves the page before it is on its way, and is never
 * kept in state, in a cache, in storage or in a log, so after any failure it has to be pasted again.
 */
export function BybitKeyForm({
  onSaved,
  onCancel,
  name,
}: {
  onSaved: () => void
  /** Given when the key replaces one that works. */
  onCancel?: () => void
  /** The name of the key being replaced, so saving does not drop it. */
  name?: string
}) {
  const save = useSaveKey()
  const key = useRef<HTMLInputElement>(null)
  const secret = useRef<HTMLInputElement>(null)
  const label = useRef<HTMLInputElement>(null)
  const sending = useRef(false)
  const [pending, setPending] = useState(false)
  const [problems, setProblems] = useState({ key: false, secret: false })
  const [failure, setFailure] = useState<string | null>(null)

  // Opened by "Replace key": carry the focus into what opened.
  const replaces = onCancel !== undefined
  useEffect(() => {
    if (replaces) key.current?.focus()
  }, [replaces])

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    // A ref, not the state: a second submit can arrive before the next render.
    if (sending.current) return
    const body = {
      api_key: key.current!.value.trim(),
      api_secret: secret.current!.value.trim(),
      label: label.current!.value.trim() || null,
    }
    const bad = { key: !KEY.test(body.api_key), secret: !isSecret(body.api_secret) }
    setProblems(bad)
    setFailure(null)
    if (bad.key || bad.secret) {
      ;(bad.key ? key : secret).current!.focus() // nothing was sent
      return
    }
    secret.current!.value = '' // gone from the page before it is on its way
    sending.current = true
    setPending(true)
    try {
      await save(body)
      if (key.current) key.current.value = ''
      onSaved()
    } catch (error) {
      setFailure(errorMessage(error))
      secret.current?.focus() // where the next step is
    } finally {
      sending.current = false
      setPending(false)
    }
  }

  return (
    <form
      method="post"
      noValidate
      onSubmit={(e) => void submit(e)}
      className="flex flex-col gap-3 rounded-lg border bg-card p-4"
    >
      <h3 className="text-sm font-medium">Connect the key</h3>
      <Field
        id="bybit-key"
        label="API key"
        ref={key}
        className="price"
        problem={
          problems.key
            ? 'Paste the API key exactly as Bybit shows it: letters and numbers only.'
            : null
        }
      />
      <Field
        id="bybit-secret"
        label="API secret"
        help="Hidden while you paste it. Swellchart encrypts it and cannot show it again."
        ref={secret}
        className="price secret-text"
        problem={
          problems.secret
            ? 'Paste the API secret exactly as Bybit shows it: letters and numbers only.'
            : null
        }
      />
      <Field
        id="bybit-label"
        label="Name (optional)"
        help="For example: main account, read-only"
        ref={label}
        maxLength={60}
        defaultValue={name}
      />
      {failure && (
        <p role="alert" className="text-sm text-destructive">
          {/[.!?]$/.test(failure) ? failure : `${failure}.`} The secret was cleared from this page.
          Paste it again to retry.
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" className="h-10 md:h-8" disabled={pending}>
          {pending && <Loader2 className="animate-spin" aria-hidden />}
          {pending ? 'Connecting…' : onCancel ? 'Replace key' : 'Connect'}
        </Button>
        {onCancel && (
          <Button
            type="button"
            variant="outline"
            className="h-10 md:h-8"
            disabled={pending}
            onClick={onCancel}
          >
            Cancel
          </Button>
        )}
      </div>
    </form>
  )
}
