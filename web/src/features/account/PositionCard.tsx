import { TriangleAlert } from 'lucide-react'

import { Hint } from '@/components/Hint'
import type { TermKey } from '@/features/help/terms'
import { SideBadge } from '@/features/plans/parts'
import type { MarginMode, Position, PositionExit } from '@/lib/account'
import { formatClock } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { cn } from '@/lib/utils'
import { Age } from './Age'
import { amountText, priceText, signedText, sizeText } from './format'

/** Stops first, then by price. */
const sorted = (exits: readonly PositionExit[]) =>
  [...exits].sort(
    (a, b) => Number(a.kind !== 'stop') - Number(b.kind !== 'stop') || a.price - b.price,
  )

function warnings(p: Position): string[] {
  const out: string[] = []
  const trailing = p.trailing_stop !== null
  if (p.stop === null) {
    out.push(
      trailing
        ? 'This position has no fixed stop. Its trailing stop may not be active yet.'
        : 'No stop on this position.',
    )
    if (p.auto_add_margin) {
      out.push(
        `Auto-add margin is on and there is no ${trailing ? 'fixed stop' : 'stop'}: you can lose more than this position's margin.`,
      )
    }
  } else if (!p.stop_covers_all) {
    out.push('The stop covers only part of the position.')
  }
  return out
}

function Figure({ term, children }: { term: TermKey; children: string }) {
  return (
    <div className="flex min-w-0 flex-col">
      <dt className="text-xs text-muted-foreground">
        <Hint term={term} />
      </dt>
      <dd className="price break-words">{children}</dd>
    </div>
  )
}

export function PositionCard({
  position: p,
  marginMode,
  instruments,
  now,
  stale,
}: {
  position: Position
  marginMode: MarginMode | null
  instruments: readonly Instrument[] | undefined
  now: number
  stale: boolean
}) {
  const price = (value: number | null) => priceText(value, p.instrument, instruments)
  const pnl = p.unrealised_pnl
  const liquidation =
    p.liq_price === null
      ? 'Not given by Bybit'
      : marginMode === 'cross'
        ? `≈ ${price(p.liq_price)} estimate`
        : price(p.liq_price)
  return (
    <article className="flex flex-col gap-3 rounded-lg border bg-card p-4 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex flex-wrap items-center gap-x-2">
          <h3 className="font-medium">{p.symbol}</h3>
          <SideBadge side={p.side} />
          <span className="price">{sizeText(p.qty, p.symbol)}</span>
          {p.position_idx !== 0 && (
            <span className="text-xs text-muted-foreground">Hedge mode</span>
          )}
        </div>
        <p className="ml-auto flex flex-col items-end">
          <span className="text-xs text-muted-foreground">
            <Hint term="unrealised" />
          </span>
          <span
            className={cn(
              'price font-medium',
              pnl !== null && pnl > 0 && 'text-bull',
              pnl !== null && pnl < 0 && 'text-bear',
            )}
          >
            {pnl === null ? '—' : signedText(pnl, p.settle_coin)}
          </span>
        </p>
      </div>

      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Figure term="your-entry">{price(p.entry_price)}</Figure>
        <Figure term="mark-price">{price(p.mark_price)}</Figure>
        <Figure term="your-liquidation">{liquidation}</Figure>
        <Figure term="leverage">{p.leverage === null ? '—' : `${p.leverage}×`}</Figure>
        <Figure term="margin">{amountText(p.margin, p.settle_coin)}</Figure>
      </dl>

      <div className="flex flex-col gap-1">
        <h4 className="text-xs text-muted-foreground">Stops and take-profits</h4>
        {p.exits.length === 0 && p.trailing_stop === null ? (
          <p>None set.</p>
        ) : (
          <ul className="flex flex-col gap-0.5">
            {sorted(p.exits).map((e, i) => (
              <li key={i}>
                {e.kind === 'stop' ? 'Stop' : 'Take-profit'}{' '}
                <span className="price">{price(e.price)}</span> ·{' '}
                {e.qty === null ? 'whole position' : sizeText(e.qty, p.symbol)}
              </li>
            ))}
            {p.trailing_stop !== null && (
              <li>
                Trailing stop · <span className="price">{price(p.trailing_stop)}</span> from the
                best price
              </li>
            )}
          </ul>
        )}
      </div>

      {warnings(p).map((text) => (
        <p key={text} className="flex gap-2 text-warning">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          {text}
        </p>
      ))}
      {p.auto_add_margin && p.stop !== null && (
        <p className="text-muted-foreground">
          Auto-add margin is on: Bybit adds margin from your balance.
        </p>
      )}

      <p className="flex flex-wrap items-center gap-x-3 text-xs text-muted-foreground">
        {p.opened_at && <span>Opened {formatClock(p.opened_at, new Date(now))}</span>}
        <Age iso={p.read_at} now={now} stale={stale} />
      </p>
    </article>
  )
}
