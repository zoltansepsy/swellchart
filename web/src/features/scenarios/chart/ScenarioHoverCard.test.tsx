import { act, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { createChartStore } from '@/features/chart/chartStore'
import type { ChartController } from '@/features/chart/controller'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { ScenarioHoverCard } from '@/features/scenarios/chart/ScenarioHoverCard'
import { fixtureBars } from '@/test/candles'
import { fixtureScenarios } from '@/test/scenarioFixtures'

const shown = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' }).slice(
  0,
  5,
)
const first = shown[0]!

function setup(lastClose: number | null = 100, width = 800) {
  const store = createChartStore()
  const value = {
    store,
    decimals: 2,
    controller: { lastClose } as unknown as ChartController,
    chart: { chartElement: () => ({ clientWidth: width }) },
  } as unknown as ChartContextValue
  const view = render(
    <ChartContext.Provider value={value}>
      <ScenarioHoverCard shown={shown} />
    </ChartContext.Provider>,
  )
  return { store, ...view }
}

const hover = (store: ReturnType<typeof setup>['store'], id: string, x = 100, y = 50) =>
  act(() => store.setState({ hovered: { id, x, y } }))

describe('ScenarioHoverCard', () => {
  it('shows nothing until a count is hovered', () => {
    const { container } = setup()
    expect(container).toBeEmptyDOMElement()
  })

  it('describes a hovered line and sits beside the pointer, hidden from screen readers', () => {
    const { store, container } = setup()
    hover(store, `scn|${first.scenario_id}|line`)
    const card = container.firstElementChild as HTMLElement
    expect(card).toHaveAttribute('aria-hidden', 'true')
    expect(card).toHaveTextContent(/click to inspect/)
    expect(card.style.left).toBe('112px')
    expect(card.style.top).toBe('62px')
  })

  it('adds the distance from the last close to the invalidation level', () => {
    const { store } = setup(first.invalidation.price * 1.1)
    hover(store, `scn|${first.scenario_id}|inv`)
    expect(screen.getByText(/^Invalidation .* from the last close$/)).toBeInTheDocument()
    expect(screen.getByText(/−9\.1%|-9\.1%/)).toBeInTheDocument()
  })

  it('leaves the distance out when the last close is unknown', () => {
    const { store } = setup(null)
    hover(store, `scn|${first.scenario_id}|inv`)
    expect(screen.queryByText(/from the last close/)).toBeNull()
    expect(screen.getByText(/^Invalidation /)).toBeInTheDocument()
  })

  it('flips to the left of the pointer near the right edge', () => {
    const { store, container } = setup(100, 400)
    hover(store, `scn|${first.scenario_id}|line`, 300, 20)
    const card = container.firstElementChild as HTMLElement
    expect(card.style.left).toBe('')
    expect(card.style.right).toBe('112px')
  })

  it('shows nothing for another overlay’s object', () => {
    const { store, container } = setup()
    hover(store, 'gap|x|y')
    expect(container).toBeEmptyDOMElement()
  })
})
