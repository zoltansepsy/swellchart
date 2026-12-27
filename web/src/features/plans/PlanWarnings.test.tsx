import { render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { stampText } from '@/features/account/text'
import type { Plan } from '@/lib/plans'
import { connected, seedAccount } from '@/test/accountFixtures'
import { resetStores } from '@/test/fixtures'
import { fixtureTakenPlan, planPosition } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { sortWarnings, warningInfo } from './format'
import { PlanWarnings } from './PlanWarnings'

beforeEach(resetStores)

const warnings = [
  { code: 'counter_trend', message: 'Against the trend.' },
  { code: 'something_new', message: 'New.' },
  { code: 'account_fee_old', message: 'Old fee.' },
  { code: 'position_stop_differs', message: 'The stop is closer.' },
  { code: 'position_no_stop', message: 'There is no stop on your BTCUSDT position.' },
  { code: 'position_size_risks_more', message: 'It risks more.' },
]

function show(over: Partial<Plan>) {
  render(
    <Providers seed={(c) => seedAccount(c, { account: connected() })}>
      <PlanWarnings plan={fixtureTakenPlan({ warnings, ...over })} />
    </Providers>,
  )
  return screen.findByRole('list', { name: 'Warnings' })
}

const items = (list: HTMLElement) => within(list).getAllByRole('listitem')

describe('plan warnings', () => {
  it('sorts by what can cost most, unknown codes last', () => {
    expect(sortWarnings(warnings).map((w) => w.code)).toEqual([
      'position_no_stop',
      'position_size_risks_more',
      'position_stop_differs',
      'account_fee_old',
      'counter_trend',
      'something_new',
    ])
    expect(warningInfo('something_new').title).toBe('Warning')
    expect(warningInfo('position_auto_margin').severe).toBe(true)
  })

  it('marks the severe ones and says what can be done', async () => {
    const list = items(await show({ position: planPosition() }))
    expect(list[0]).toHaveTextContent(
      'No full stop at Bybit. There is no stop on your BTCUSDT position. Swellchart cannot set one. You can set it at Bybit.',
    )
    expect(within(list[0]!).getByText('No full stop at Bybit.')).toHaveClass('text-destructive')
    expect(within(list[2]!).getByText('Stop differs from the plan.')).not.toHaveClass(
      'text-destructive',
    )
    expect(screen.getByText('6 things need your attention')).toHaveClass('text-destructive')
  })

  it('has nothing red on old positions, and says from when they are', async () => {
    const position = planPosition({ old: true, read_at: '2026-12-23T09:50:00Z' })
    const list = items(await show({ position }))
    expect(within(list[0]!).getByText('No full stop at Bybit.')).not.toHaveClass('text-destructive')
    expect(screen.getByText('6 things need your attention')).toHaveClass('text-warning')
    expect(list[0]).toHaveTextContent(`As of ${stampText(position.read_at)}.`)
    expect(list.at(-1)).not.toHaveTextContent('As of')
  })

  it('does not repeat a time the server already named', async () => {
    const position = planPosition({ old: true })
    const list = await show({
      position,
      warnings: [{ code: 'position_no_stop', message: 'No stop. As of 2026-12-23 09:50 UTC.' }],
    })
    expect(list.textContent!.match(/As of/g)).toHaveLength(1)
  })

  it.each(['closed', 'expired', 'dismissed'] as const)(
    'raises no alarm on a %s plan, and keeps the warnings',
    async (status) => {
      const list = await show({
        status,
        warnings: [
          { code: 'position_no_stop', message: 'There is no stop on your BTCUSDT position.' },
        ],
        counter_trend: true,
      })
      expect(screen.getByText('Warnings when the plan was made')).toHaveClass(
        'text-muted-foreground',
      )
      expect(screen.queryByText(/your attention/)).toBeNull()
      expect(screen.getByText('No full stop at Bybit.')).not.toHaveClass('text-destructive')
      expect(items(list).map((li) => li.textContent)).toEqual([
        'No full stop at Bybit. There is no stop on your BTCUSDT position.',
        'Against the larger trend. The next longer candles pointed the other way.',
      ])
    },
  )
})
