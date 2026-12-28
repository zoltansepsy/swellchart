import { useEffect, useId, useRef, useState, type ReactNode } from 'react'

import { ErrorState } from '@/components/ErrorState'
import { Hint } from '@/components/Hint'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { useEstimate } from '@/features/backtests/api'
import { StartDialog, type StartSummary } from '@/features/backtests/StartDialog'
import {
  inOrder,
  initialValues,
  lastYear,
  skipsATimeframe,
  startErrors,
  toRange,
  yesterday,
  type StartValues,
} from '@/features/backtests/startForm'
import { candleName } from '@/features/backtests/words'
import { label as termLabel, type TermKey } from '@/features/help/terms'
import { Notice } from '@/features/settings/Notice'
import { errorMessage } from '@/features/settings/messages'
import { ApiError } from '@/lib/api'
import {
  cpuHoursText,
  durationText,
  marketText,
  rangeText,
  type BacktestEstimate,
} from '@/lib/backtests'
import type { Timeframe } from '@/lib/contract'

interface StartPanelProps {
  params: URLSearchParams
  analysed: Timeframe[]
  backfillStart: string
  equity: number | null
  /** Where the pre-filled equity came from. */
  equityHint?: string
  isAdmin: boolean
  dialogOpen: boolean
  onDialogOpenChange: (open: boolean) => void
  /** The member asked for the form: it takes the focus. */
  asked: boolean
  /** Absent when there is nothing to go back to. */
  onClose?: () => void
}

function Field({
  label,
  error,
  hint,
  term,
  children,
}: {
  term?: TermKey
  label: string
  error?: string
  hint?: string
  children: (props: {
    id: string
    'aria-invalid': boolean
    'aria-describedby'?: string
  }) => ReactNode
}) {
  const id = useId()
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center gap-2">
        <Label htmlFor={id}>{label}</Label>
        {term && <Hint term={term} name={label} bare />}
      </div>
      {children({
        id,
        'aria-invalid': !!error,
        'aria-describedby': error ? `${id}-error` : hint ? `${id}-hint` : undefined,
      })}
      {hint && !error && (
        <span id={`${id}-hint`} className="text-xs text-muted-foreground">
          {hint}
        </span>
      )}
      {error && (
        <span id={`${id}-error`} className="text-xs text-destructive">
          {error}
        </span>
      )}
    </div>
  )
}

/** Why the range differs from the one asked for, and what to do about it. */
function Trimmed({ estimate, isAdmin }: { estimate: BacktestEstimate; isAdmin: boolean }) {
  // Loading older data only helps when the start was cut.
  const older = estimate.start > estimate.requested_start
  return (
    <Notice>
      There is 1m price data only from {rangeText(estimate.start, estimate.end)}, so the run covers
      that and not {rangeText(estimate.requested_start, estimate.requested_end)}.
      {older &&
        (isAdmin
          ? ' Load older 1m data first for a longer run (README, Market data).'
          : ' Ask an admin to load older data for a longer run.')}
    </Notice>
  )
}

export function StartPanel({
  params,
  analysed,
  backfillStart,
  equity,
  equityHint,
  isAdmin,
  dialogOpen,
  onDialogOpenChange,
  asked,
  onClose,
}: StartPanelProps) {
  const heading = useRef<HTMLHeadingElement>(null)
  // Focusing also scrolls it into view.
  useEffect(() => {
    if (asked) heading.current?.focus()
  }, [asked])
  const [now] = useState(() => Date.now())
  const [values, setValues] = useState<StartValues>(() =>
    initialValues(params, analysed, equity, now, backfillStart),
  )
  const [summary, setSummary] = useState<StartSummary | null>(null)
  const set = (change: Partial<StartValues>) => setValues((v) => ({ ...v, ...change }))
  const errors = startErrors(values, backfillStart, now)
  const range = errors.from || errors.to ? null : toRange(values)
  const estimate = useEstimate(range)
  const data = range && !estimate.isError ? estimate.data : undefined
  const fresh = data !== undefined && !estimate.isPlaceholderData

  const cost = (tfs: readonly Timeframe[], pick: 'seconds' | 'cpu_seconds') =>
    data?.timeframes.filter((c) => tfs.includes(c.timeframe)).reduce((a, c) => a + c[pick], 0) ?? 0
  const seconds = cost(values.timeframes, 'seconds')
  const ready = fresh && !errors.equity

  const review = () => {
    if (!ready) return
    const others = values.timeframes.filter((tf) => tf !== '15m')
    setSummary({
      values,
      start: data.start,
      end: data.end,
      seconds,
      cpuSeconds: cost(values.timeframes, 'cpu_seconds'),
      secondsWithout15m:
        others.length && others.length < values.timeframes.length ? cost(others, 'seconds') : null,
    })
    onDialogOpenChange(true)
  }

  const days = lastYear(now)
  const all = inOrder(analysed)

  return (
    <section
      aria-labelledby="start-heading"
      className="flex flex-col gap-4 rounded-lg border bg-card p-4"
    >
      <div className="flex items-center justify-between gap-2">
        <h2
          id="start-heading"
          ref={heading}
          tabIndex={-1}
          className="rounded-sm text-base font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          New backtest
        </h2>
        {onClose && (
          <Button variant="ghost" size="sm" onClick={onClose}>
            Close
          </Button>
        )}
      </div>
      <div className="text-sm">
        <span className="text-muted-foreground">Market: </span>
        {data ? marketText(data.instrument, data.plan_instrument) : '—'}
      </div>
      <div className="flex flex-wrap items-start gap-3">
        <Field label="From" error={errors.from}>
          {(a11y) => (
            <Input
              {...a11y}
              type="date"
              className="w-44"
              min={backfillStart}
              max={yesterday(now)}
              value={values.from}
              onChange={(e) => set({ from: e.target.value })}
            />
          )}
        </Field>
        <Field label="To (last day)" error={errors.to}>
          {(a11y) => (
            <Input
              {...a11y}
              type="date"
              className="w-44"
              min={backfillStart}
              max={yesterday(now)}
              value={values.to}
              onChange={(e) => set({ to: e.target.value })}
            />
          )}
        </Field>
        <div className="flex gap-1 self-start pt-5">
          <Button
            variant="outline"
            size="sm"
            onClick={() => set({ from: backfillStart, to: yesterday(now) })}
          >
            All data
          </Button>
          <Button variant="outline" size="sm" onClick={() => set(days)}>
            Last 12 months
          </Button>
        </div>
      </div>
      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1.5 text-sm font-medium">
          <Hint term="timeframe">{termLabel('timeframe')}</Hint>
        </legend>
        <ToggleGroup
          type="multiple"
          variant="outline"
          aria-label="Candle lengths"
          className="flex-wrap"
          value={values.timeframes}
          onValueChange={(next: string[]) => {
            // At least one stays on.
            if (next.length) set({ timeframes: inOrder(next as Timeframe[]) })
          }}
        >
          {all.map((tf) => {
            const one = data?.timeframes.find((c) => c.timeframe === tf)
            return (
              <ToggleGroupItem
                key={tf}
                value={tf}
                className="h-auto flex-col gap-0 px-3 py-1 data-[state=on]:border-primary"
              >
                <span>{candleName(tf)}</span>
                <span className="price text-xs text-muted-foreground">
                  {one ? `adds ${durationText(one.seconds)}` : '—'}
                </span>
              </ToggleGroupItem>
            )
          })}
        </ToggleGroup>
        {analysed.includes('15m') && (
          <p className="text-xs text-muted-foreground">
            15m candles take most of the time, so they are off by default. Without them there are no
            15m plans in the report.
          </p>
        )}
        {isAdmin && skipsATimeframe(values.timeframes, analysed) && (
          <p className="text-xs text-muted-foreground">
            A calibration needs every candle length from the lowest one up.
          </p>
        )}
      </fieldset>
      <Field
        label="Account equity (USD)"
        term="equity"
        error={errors.equity}
        // Not beside a figure the member has changed.
        hint={values.equity === String(equity) ? equityHint : undefined}
      >
        {(a11y) => (
          <Input
            {...a11y}
            type="number"
            inputMode="decimal"
            min={0}
            step="any"
            className="w-44"
            value={values.equity}
            onChange={(e) => set({ equity: e.target.value })}
          />
        )}
      </Field>

      {range && estimate.isError ? (
        estimate.error instanceof ApiError && estimate.error.status === 422 ? (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(estimate.error)}
          </p>
        ) : (
          <ErrorState
            compact
            title="No estimate"
            error={estimate.error}
            retrying={estimate.isFetching}
            onRetry={() => void estimate.refetch()}
          />
        )
      ) : data ? (
        <div className="flex flex-col gap-2" aria-busy={!fresh}>
          <div className="rounded-lg border p-3">
            <p>
              About <strong className="price">{durationText(seconds)}</strong> once it starts, plus
              the time in the queue.
            </p>
            <p className="text-sm text-muted-foreground">
              {rangeText(data.start, data.end)} · {data.years} {data.years === 1 ? 'year' : 'years'}
              , up to {data.workers} at a time · about{' '}
              {cpuHoursText(cost(values.timeframes, 'cpu_seconds'))} of paid server time (CPU)
            </p>
            <p className="text-xs text-muted-foreground">
              A rough figure from a test with generated data. Nothing has been timed on a real year
              yet.
            </p>
          </div>
          {data.trim_reason && <Trimmed estimate={data} isAdmin={isAdmin} />}
          {!data.service_seen && (
            <Notice>
              The backtest service has not reported yet. A run waits in the queue until it is
              deployed (README, Backtests).
            </Notice>
          )}
        </div>
      ) : (
        range && (
          <p role="status" className="text-sm text-muted-foreground">
            Working out the estimate…
          </p>
        )
      )}

      <div>
        <Button onClick={review} disabled={!ready}>
          Review and start
        </Button>
      </div>
      <StartDialog summary={summary} open={dialogOpen} onOpenChange={onDialogOpenChange} />
    </section>
  )
}
