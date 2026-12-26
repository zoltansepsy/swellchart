/**
 * Every kind of plan card the fixtures make, for the test that holds its figures against the card
 * as it was before (`PlanFigures.test.tsx`).
 */
import type { QueryClient } from '@tanstack/react-query'

import { matchKeys } from '@/features/matches/queries'
import type { Account } from '@/lib/account'
import type { Plan } from '@/lib/plans'
import { queryKeys } from '@/lib/queryKeys'
import { connected, seedAccount } from '@/test/accountFixtures'
import { withFigure } from '@/test/calibrationFixtures'
import { matchList, updateMatch } from '@/test/matchFixtures'
import {
  fixtureArmedThrustPlan,
  fixtureClosedPlan,
  fixtureDismissedPlan,
  fixtureExpiredPlan,
  fixturePlan,
  fixtureReducedPlan,
  fixtureShortPlan,
  fixtureTakenPlan,
  fixtureThrustPlan,
  planPosition,
} from '@/test/planFixtures'
import { dueSoonReleases } from '@/test/releaseFixtures'
import { flatWhenPlanned, seedNoTrend, seedTrend, seedTrendHistory } from '@/test/trendFixtures'

export interface PlanCase {
  plan: Plan
  account?: Account
  trend?: boolean
  release?: boolean
  match?: boolean
}

const cross = () => connected({ margin_mode: 'cross' })
const held = (changes: Parameters<typeof planPosition>[0] = {}) =>
  fixtureTakenPlan({ position: planPosition(changes) })

export const PLAN_CASES: Record<string, () => PlanCase> = {
  proposed: () => ({ plan: fixturePlan() }),
  short: () => ({ plan: fixtureShortPlan() }),
  taken: () => ({ plan: fixtureTakenPlan() }),
  closed: () => ({ plan: fixtureClosedPlan() }),
  expired: () => ({ plan: fixtureExpiredPlan() }),
  dismissed: () => ({ plan: fixtureDismissedPlan() }),
  reduced: () => ({ plan: fixtureReducedPlan() }),
  thrust: () => ({ plan: fixtureThrustPlan() }),
  armedThrust: () => ({ plan: fixtureArmedThrustPlan() }),
  calibrated: () => ({ plan: withFigure(fixturePlan()) }),
  againstTrend: () => ({ plan: fixturePlan(), trend: true }),
  releaseSoon: () => ({ plan: fixturePlan(), release: true }),
  matched: () => ({ plan: fixtureTakenPlan(), match: true }),
  position: () => ({ plan: held(), account: connected() }),
  sharedPosition: () => ({ plan: held({ shared_with: [12, 14] }), account: connected() }),
  noStopCross: () => ({
    plan: held({
      stop: null,
      stop_covers_all: false,
      auto_add_margin: true,
      risk_usd: null,
      risk_basis: 'unlimited',
    }),
    account: cross(),
  }),
  oldPosition: () => ({
    plan: held({ old: true, read_at: new Date(Date.now() - 3 * 3600_000).toISOString() }),
    account: connected({ status: 'failing', stale: true }),
  }),
}

export function seedCase(client: QueryClient, c: PlanCase) {
  seedNoTrend(client)
  if (c.trend) {
    seedTrend(client)
    seedTrendHistory(client, flatWhenPlanned)
  }
  if (c.release) client.setQueryData(queryKeys.releases, dueSoonReleases)
  if (c.account) seedAccount(client, { account: c.account, positions: [] })
  if (c.match) client.setQueryData(matchKeys.list, matchList([updateMatch()]))
}

/** Every number an element shows, with its "$" or "%": each once, sorted. */
export function figuresOf(element: Element): string[] {
  const read = (node: Node): string =>
    node.nodeType === Node.TEXT_NODE
      ? node.textContent!
      : node.nodeType === Node.ELEMENT_NODE
        ? ` ${[...node.childNodes].map(read).join('')} `
        : ''
  return [...new Set(read(element).match(/\$?\d(?:[\d,]*\d)?(?:\.\d+)?%?/g) ?? [])].sort()
}
