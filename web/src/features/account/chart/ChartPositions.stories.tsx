import { expect, waitFor, within } from 'storybook/test'

import { PositionChip } from '@/features/account/chart/PositionChip'
import { PositionLayer } from '@/features/account/chart/PositionLayer'
import { ChartView } from '@/features/chart/ChartView'
import { PlanLayer } from '@/features/plans/chart/PlanLayer'
import type { Account, Position } from '@/lib/account'
import type { Instrument } from '@/lib/market'
import type { Plan } from '@/lib/plans'
import { connected, position, seedAccount } from '@/test/accountFixtures'
import { ChartStory } from '@/test/ChartHarness'
import { candlesState, fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { planFromBars, seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'
import preview from '../../../../.storybook/preview'

const SPOT = instruments[0]!
const PERP = instruments[1]!
const hourly = fixtureBars({ count: 300, tf: '1h', volatility: 0.004 })
const plan = planFromBars(hourly, '1h')
const close = hourly.at(-1)!.close
const at = (f: number) => Math.round(close * f * 10) / 10

/** A position around the last close, so that its lines are in view. */
function around(changes: Partial<Position> = {}): Position {
  return position({
    entry_price: at(0.996),
    mark_price: close,
    // Clear of the pane's lower edge on a phone: a line on the edge is named as inside or below it
    // by what was drawn first, and the picture would differ from run to run.
    liq_price: at(0.98),
    stop: at(0.986),
    take_profit: at(1.014),
    exits: [
      { kind: 'stop', price: at(0.986), qty: null, source: 'position' },
      { kind: 'take_profit', price: at(1.014), qty: 0.05, source: 'order' },
    ],
    ...changes,
  })
}

function Story({
  instrument = PERP,
  positions = [around()],
  account = connected(),
  shown,
}: {
  instrument?: Instrument
  positions?: Position[]
  account?: Account
  shown?: Plan
}) {
  return (
    <Providers
      seed={(c) => {
        seedAccount(c, { account, positions })
        if (shown) seedPlanQueries(c, { plans: [shown] })
      }}
    >
      <ChartStory
        instrument={instrument}
        timeframe="1h"
        candles={candlesState(hourly)}
        legendExtra={[{ owner: 'positions', node: <PositionChip instrument={instrument} /> }]}
        overlays={
          <>
            <PositionLayer instrument={instrument} />
            {shown && <PlanLayer instrument={instrument} />}
          </>
        }
      />
    </Providers>
  )
}

function start(instrument: Instrument = PERP, shown?: Plan) {
  return () => {
    resetStores()
    useUi.setState({
      instrument: instrument.key,
      timeframe: '1h',
      selection: shown ? { kind: 'plan', id: String(shown.id) } : null,
    })
  }
}

/** Opens the list once the chart has its candles: the marks stand at their prices. */
async function openList(canvas: HTMLElement, user: { click: (e: Element) => Promise<void> }) {
  await waitFor(() => expect(canvas.querySelector('[data-chart-ready="true"]')).not.toBeNull())
  await user.click(await within(canvas).findByRole('button', { name: 'What is on the chart now' }))
  const list = await within(document.body).findByRole('dialog', {
    name: 'What is on the chart now',
  })
  await within(list).findByRole('button', { name: /entry/i })
  return list
}

const meta = preview.meta({
  title: 'Chart/Positions',
  component: ChartView,
  parameters: { layout: 'fullscreen' },
})

export const Long = meta.story({ beforeEach: start(), render: () => <Story /> })

const taken: Plan = { ...plan, status: 'taken' }

/** The position over the selected plan it was taken from. */
export const WithPlan = meta.story({
  beforeEach: start(PERP, taken),
  render: () => <Story shown={taken} />,
})

export const Short = meta.story({
  beforeEach: start(),
  render: () => (
    <Story
      positions={[
        around({
          side: 'short',
          entry_price: at(1.004),
          liq_price: at(1.022),
          exits: [
            { kind: 'stop', price: at(1.014), qty: null, source: 'position' },
            { kind: 'take_profit', price: at(0.986), qty: null, source: 'position' },
          ],
        }),
      ]}
    />
  ),
})

/** Cross margin: an estimated liquidation price, and nothing that closes the position. */
export const NoStop = meta.story({
  beforeEach: start(),
  render: () => (
    <Story
      account={connected({ margin_mode: 'cross' })}
      positions={[around({ exits: [], stop: null, stop_covers_all: false })]}
    />
  ),
})

/** The list "What is on the chart now", with a position that has no stop. */
export const List = meta.story({
  beforeEach: start(),
  render: NoStop.input.render!,
  play: async ({ canvasElement, userEvent }) => {
    await openList(canvasElement, userEvent)
  },
})

/** The card of that position's entry, chosen in the list: its warning comes first. */
export const Card = meta.story({
  beforeEach: start(),
  render: NoStop.input.render!,
  play: async ({ canvasElement, userEvent }) => {
    const list = await openList(canvasElement, userEvent)
    await userEvent.click(within(list).getByRole('button', { name: /entry/i }))
    await within(document.body).findByTestId('chart-hint')
  },
})

export const Hedge = meta.story({
  beforeEach: start(),
  render: () => (
    <Story
      positions={[
        around({ position_idx: 1 }),
        around({
          stop_covers_all: false,
          position_idx: 2,
          side: 'short',
          qty: 0.04,
          entry_price: at(1.006),
          liq_price: null,
          exits: [{ kind: 'stop', price: at(1.018), qty: 0.02, source: 'order' }],
        }),
      ]}
    />
  ),
})

export const Old = meta.story({
  beforeEach: start(),
  render: () => (
    <Story
      positions={[around({ read_at: new Date(Date.now() - 3 * 3600_000).toISOString() })]}
      account={connected({
        status: 'failing',
        stale: true,
        last_sync_at: new Date(Date.now() - 3 * 3600_000).toISOString(),
      })}
    />
  ),
})

/** On the spot chart: a chip that leads to the perpetual, and no lines. */
export const OtherMarket = meta.story({
  beforeEach: start(SPOT),
  render: () => <Story instrument={SPOT} />,
})
