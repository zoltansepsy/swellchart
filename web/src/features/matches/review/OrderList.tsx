import { useId, type ReactNode } from 'react'

import { sizeText, stampText } from '@/features/account/text'
import { formatExactPrice } from '@/features/plans/format'
import { formatPrice } from '@/lib/format'
import type { MatchFill } from '@/lib/matches'
import { shownPrice, type Order } from './draft'

const NewMark = ({ children }: { children: ReactNode }) => (
  <span className="ml-2 rounded-md border px-1 text-xs font-medium">{children}</span>
)

interface Props {
  title: string
  orders: readonly Order[]
  symbol: string
  decimals: number
  /** Marks the orders that have no fill in the stored match yet. */
  markNew?: boolean
  /** With checkboxes: which are ticked, and what ticking one does. */
  ticked?: ReadonlySet<string>
  busy?: boolean
  onToggle?: (id: string) => void
}

export function OrderList({
  title,
  orders,
  symbol,
  decimals,
  markNew,
  ticked,
  busy,
  onToggle,
}: Props) {
  const id = useId()
  const price = (n: number) => formatPrice(n, decimals)
  const exact = (f: MatchFill) => formatExactPrice(shownPrice(f.price, decimals), decimals)
  return (
    <section aria-labelledby={id} className="flex flex-col gap-1">
      <h3 id={id} className="text-sm font-medium">
        {title}
      </h3>
      <ul className="flex flex-col divide-y rounded-lg border">
        {orders.map((o) => {
          const fresh = markNew ? o.fills.filter((f) => f.linked === false).length : 0
          const line = (
            <span className="price min-w-0">
              {sizeText(o.qty, symbol)} at {price(o.price)} · {stampText(o.at)}
              {o.fills.length > 1 && ` · ${o.fills.length} fills`}
              {fresh > 0 && (
                <NewMark>
                  {fresh === o.fills.length
                    ? 'New'
                    : `${fresh} new ${fresh === 1 ? 'fill' : 'fills'}`}
                </NewMark>
              )}
            </span>
          )
          return (
            <li key={o.id} className="flex flex-col px-2">
              {ticked && onToggle ? (
                <label className="flex min-h-11 cursor-pointer items-center gap-2 md:min-h-8">
                  <input
                    type="checkbox"
                    className="size-4 shrink-0 accent-primary"
                    checked={ticked.has(o.id)}
                    aria-disabled={busy || undefined}
                    onChange={() => !busy && onToggle(o.id)}
                  />
                  {line}
                </label>
              ) : (
                <p className="flex min-h-9 items-center md:min-h-8">{line}</p>
              )}
              {o.fills.length > 1 && (
                <details className="pb-1 text-xs text-muted-foreground">
                  <summary className="cursor-pointer">Its fills</summary>
                  <ul className="mt-1 flex flex-col gap-0.5">
                    {o.fills.map((f) => (
                      <li key={f.exec_id} className="price">
                        {sizeText(f.qty, symbol)} at {exact(f)} · {stampText(f.ts)}
                        {markNew && f.linked === false && <NewMark>New</NewMark>}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
