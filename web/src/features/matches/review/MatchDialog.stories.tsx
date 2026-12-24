import { useEffect } from 'react'
import { screen } from 'storybook/test'

import { MatchDialogHost } from '@/features/matches/MatchDialogHost'
import MatchDialog from '@/features/matches/review/MatchDialog'
import type { Match } from '@/lib/matches'
import { resetStores } from '@/test/fixtures'
import {
  closedMatch,
  confirmedMatch,
  firstOrder,
  match,
  matchList,
  secondOrder,
  seedMatches,
  twoOrders,
  updateMatch,
} from '@/test/matchFixtures'
import { fixturePlan, fixtureTakenPlan, seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { useMatchReview } from '@/stores/matchReview'
import preview from '../../../../.storybook/preview'

const PLANS = () => [
  fixturePlan(),
  fixturePlan({ id: 104, timeframe: '4h', setup_type: 'wave_5' }),
  fixtureTakenPlan({
    journal: [
      {
        id: 1,
        taken: true,
        fill_price: 101_250,
        exit_price: null,
        notes: null,
        created_at: '2026-12-21T09:20:00Z',
        from_fills: true,
      },
    ],
  }),
]

function Open({ match: open, list = [open] }: { match: Match; list?: Match[] }) {
  useEffect(() => useMatchReview.getState().open(open), [open])
  return (
    <Providers
      seed={(c) => {
        seedPlanQueries(c, { plans: PLANS() })
        seedMatches(c, list)
      }}
    >
      <MatchDialogHost />
    </Providers>
  )
}

/** Answers what a save asks for, so that a story can show what follows it. */
function answering(status: number, body: unknown, list: Match[] = []) {
  return () => {
    const real = window.fetch
    window.fetch = async (input, init) => {
      const url = input instanceof Request ? input.url : String(input)
      const json = (code: number, value: unknown) =>
        new Response(JSON.stringify(value), {
          status: code,
          headers: { 'content-type': 'application/json' },
        })
      if (init?.method === 'POST') return json(status, body)
      if (url.endsWith('/matches')) return json(200, matchList(list))
      return real(input, init)
    }
    return () => {
      window.fetch = real
    }
  }
}

const meta = preview.meta({
  title: 'Matches/Dialog',
  component: MatchDialog,
  parameters: { layout: 'fullscreen' },
  args: {
    open: true,
    match: match(),
    opening: 1,
    onClose: () => {},
    onCloseAutoFocus: () => {},
  },
  beforeEach: resetStores,
})

/** A screenshot holds the clock, so these are made when the story renders. */
export const Proposed = meta.story({
  render: () => <Open match={match({ other_plans: [104] })} />,
})
export const TwoOrders = meta.story({ render: () => <Open match={twoOrders()} /> })
export const MoreFills = meta.story({ render: () => <Open match={updateMatch()} /> })
export const Closed = meta.story({ render: () => <Open match={closedMatch()} /> })
export const Confirmed = meta.story({
  render: () => <Open match={confirmedMatch({ other_plans: [104] })} />,
})

export const PlanWithItsOwnMatch = meta.story({
  render: () => {
    const open = match({ fills: [secondOrder()], qty: 0.04, other_plans: [104] })
    const theirs = confirmedMatch({ plan_id: 104, fills: firstOrder(true), qty: 0.08 })
    return <Open match={open} list={[open, theirs]} />
  },
  play: async ({ userEvent }) => {
    await userEvent.click(await screen.findByRole('radio', { name: /#104/ }))
  },
})

export const NoneOfMyPlans = meta.story({
  render: () => <Open match={closedMatch()} />,
  play: async ({ userEvent }) => {
    await userEvent.click(await screen.findByRole('radio', { name: 'None of my plans' }))
  },
})

export const NewFill = meta.story({
  render: () => <Open match={match()} list={[twoOrders()]} />,
})

export const Refused = meta.story({
  beforeEach: () => answering(409, { detail: 'These fills are older than the plan' }, [match()])(),
  render: () => <Open match={match()} />,
  play: async ({ userEvent }) => {
    await userEvent.click(await screen.findByRole('button', { name: 'Confirm' }))
  },
})

export const Saved = meta.story({
  beforeEach: answering(200, { plan: fixturePlan({ status: 'taken' }), left: null }),
  render: () => <Open match={match()} />,
  play: async ({ userEvent }) => {
    await userEvent.click(await screen.findByRole('button', { name: 'Confirm' }))
  },
})
