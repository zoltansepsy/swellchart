import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import type { ScenarioDetail } from '@/features/scenarios/api'
import { useFolds } from '@/components/foldStore'
import { ScenarioTreeSection } from '@/features/scenarios/ScenarioTree'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { mtfScenarios } from '@/test/mtfFixtures'
import { Providers } from '@/test/Providers'
import { fixtureDetail } from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'

const all = mtfScenarios()
const day = all['1d'][0]!
const week = all['1w'][0]!
const hours = all['4h'][0]!

function detail(extra: Partial<ScenarioDetail> = {}): ScenarioDetail {
  return {
    ...fixtureDetail(day),
    tree: { ancestors: [week], children: [hours], score: 0.62 },
    ...extra,
  }
}

function view(d: ScenarioDetail, current = true) {
  return render(
    <Providers path="/scenarios">
      <ScenarioTreeSection detail={d} current={current} />
    </Providers>,
  )
}

beforeEach(() => {
  resetStores()
  useFolds.setState({ 'count-tree': true })
  fakeApi({})
})

describe('ScenarioTreeSection', () => {
  it('lists ancestors, the count and its children, with the count marked', () => {
    view(detail())
    const list = screen.getByRole('list', { name: 'Tree of counts' })
    const rows = within(list).getAllByRole('listitem')
    expect(rows).toHaveLength(3)
    expect(rows[0]).toHaveTextContent('1w')
    expect(rows[1]).toHaveAttribute('aria-current', 'true')
    expect(rows[2]).toHaveTextContent('4h')
    expect(
      screen.getByText('Score of these counts together 0.62 of 1: a ranking, not a probability.'),
    ).toBeInTheDocument()
  })

  it('selects another count in the tree', async () => {
    view(detail())
    await userEvent.click(within(screen.getByRole('list')).getAllByRole('button')[0]!)
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: week.scenario_id })
  })

  it('says so when no tree is stored or the count is not current', () => {
    view(detail({ tree: null }), false)
    expect(screen.getByText('No parent or child counts are stored.')).toBeInTheDocument()
    expect(screen.getByText('Not current, so it is in no tree now.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /grid|Replay/ })).not.toBeInTheDocument()
  })

  it('hides children past the limit and counts them', () => {
    const many = Array.from({ length: 11 }, () => hours)
    view(detail({ tree: { ancestors: [], children: many, score: 0.5 } }))
    expect(screen.getByText('+3 more')).toBeInTheDocument()
  })

  it('shows the count on the grid, desktop only', async () => {
    useUi.setState({ layoutMode: 'desktop' })
    view(detail())
    await userEvent.click(screen.getByRole('button', { name: 'Show on the 2 × 2 grid' }))
    expect(useUi.getState().chartLayout).toBe('grid')
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: day.scenario_id })
  })

  it('has no grid button on a phone, and replays from the count', async () => {
    useUi.setState({ layoutMode: 'phone' })
    view(detail())
    expect(screen.queryByRole('button', { name: /grid/ })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Replay this count' }))
    expect(useReplay.getState().instrument).toBe(day.instrument)
  })

  it('shows each position and the next move, which can be against the count', () => {
    // In wave 4 of an upward impulse: the count points up, the next move is down.
    const wave4 = {
      ...day,
      direction: 'up' as const,
      waves: day.waves.map((w, i) => ({ ...w, confirmed: i < 3 })).slice(0, 4),
      position: 'Wave 4 in progress',
    }
    view(detail({ scenario: wave4 }))
    const row = within(screen.getByRole('list')).getAllByRole('listitem')[1]!
    expect(row).toHaveTextContent('next ↓ down')
    expect(row).toHaveTextContent(/in progress/)
  })

  it('renders nothing when the backend sends no tree', () => {
    view(detail({ tree: undefined }))
    expect(screen.queryByText('Larger and smaller waves')).not.toBeInTheDocument()
  })
})
