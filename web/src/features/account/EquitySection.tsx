import { Link } from 'react-router'

import { formatRate, formatUsd } from '@/features/plans/format'
import type { Connection, Figures } from '@/lib/account'
import { Age } from './Age'
import { amountText, MARGIN_MODE } from './format'
import { isOld } from './freshness'

/** Which fee plans are sized with. */
function FeeInUse({ figures }: { figures: Figures | undefined }) {
  const settings = (
    <Link to="/settings/fees" className="underline underline-offset-3">
      Settings › Fees and slippage
    </Link>
  )
  switch (figures?.fee_source) {
    case 'account':
      return 'Plans use your taker rate on both sides.'
    case 'own':
      return (
        <>
          Plans use your own rate, {formatRate(figures.fee_per_side)}, from {settings}.
        </>
      )
    case 'default':
      return `Plans use the default rate, ${formatRate(figures.fee_per_side)}.`
    default:
      return <>Plans use the fees in {settings}.</>
  }
}

/** What the account is worth, coin by coin, and what Bybit charges it. */
export function EquitySection({
  connection: c,
  figures,
  now,
}: {
  connection: Connection
  /** Absent from an older API. */
  figures?: Figures
  now: number
}) {
  const old = isOld(c, now)
  return (
    <>
      <section className="flex flex-col gap-2 rounded-lg border bg-card p-4">
        <h2 className="text-sm font-medium">Equity</h2>
        {c.equity === null ? (
          <p className="text-sm text-muted-foreground">Not read yet.</p>
        ) : (
          <>
            <dl>
              <dt className="text-xs text-muted-foreground">
                What your Unified Trading Account is worth, open results included
              </dt>
              <dd className="price text-xl font-semibold">{formatUsd(c.equity.usd)}</dd>
            </dl>
            <p className="flex flex-wrap items-center gap-x-3 text-xs text-muted-foreground">
              <Age iso={c.equity.read_at} now={now} stale={old} />
              <span>
                {c.margin_mode === null ? 'Margin mode not read yet' : MARGIN_MODE[c.margin_mode]}
              </span>
            </p>
            {c.equity.coins.length === 0 ? (
              <p className="text-sm text-muted-foreground">No coins in this account.</p>
            ) : (
              <ul className="divide-y border-t">
                {c.equity.coins.map((coin) => (
                  <li key={coin.coin} className="flex flex-col gap-0.5 py-2 text-sm">
                    <div className="flex justify-between gap-3">
                      <span className="font-medium">{coin.coin}</span>
                      <span className="price">
                        <span className="font-sans text-xs text-muted-foreground">Worth </span>
                        {coin.usd_value === null ? '—' : formatUsd(coin.usd_value)}
                      </span>
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Balance {amountText(coin.wallet, coin.coin)} · In positions{' '}
                      {amountText(coin.position_im, coin.coin)} · In orders{' '}
                      {amountText(coin.order_im, coin.coin)}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </section>
      <section className="flex flex-col gap-1 rounded-lg border bg-card p-4">
        <h2 className="text-sm font-medium">Fee rates</h2>
        {c.fees === null ? (
          <p className="text-sm text-muted-foreground">Not read yet.</p>
        ) : (
          <>
            <p className="price text-sm">
              Maker {formatRate(c.fees.maker)} · Taker {formatRate(c.fees.taker)}
            </p>
            <p className="text-xs text-muted-foreground">
              The share Bybit takes of each trade, read for BTCUSDT. Maker: your order waited.
              Taker: it filled at once. A minus means Bybit pays you.
            </p>
            <Age iso={c.fees.read_at} now={now} stale={old} className="self-start" />
          </>
        )}
        <p className="text-xs text-muted-foreground">
          <FeeInUse figures={figures} />
        </p>
      </section>
    </>
  )
}
