import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ScenarioPicker } from '@/features/scenarios/chart/ScenarioPicker'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { settingsKeys } from '@/features/settings/queries'
import { ApiError } from '@/lib/api'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { fixtureScenarios } from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'

const all = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })

function state(over: Partial<ChartScenarios> = {}): ChartScenarios {
  const top = all.slice(0, 5)
  return {
    status: 'success',
    error: null,
    retry: vi.fn(),
    all,
    top,
    shown: top,
    highlighted: top[0]!,
    extra: null,
    // Like the hook: choosing a count selects it, and the highlighted one follows.
    select: (id) => useUi.getState().select({ kind: 'scenario', id }),
    ...over,
  }
}

beforeEach(resetStores)

describe('ScenarioPicker', () => {
  it('keeps chart names off its "Whole count" button, and frees the place with it', () => {
    const setReserved = vi.fn()
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 90, 24))
    const chart = { chartElement: () => document.body }
    const value = { chart, controller: { labels: { setReserved } } } as unknown as ChartContextValue
    const view = render(
      <ChartContext.Provider value={value}>
        <ScenarioPicker state={state()} decimals={2} />
      </ChartContext.Provider>,
    )
    expect(setReserved).toHaveBeenLastCalledWith('whole-count-row', [
      expect.anything(),
      expect.objectContaining({ x: expect.any(Number), w: expect.any(Number) }),
    ])
    view.unmount()
    expect(setReserved).toHaveBeenLastCalledWith('whole-count-row', [])
    vi.restoreAllMocks()
  })

  it('captions the bars and names each chip with plain labels', () => {
    render(<ScenarioPicker state={state()} decimals={2} />)
    expect(screen.getByText('Relative likelihood among current counts')).toBeInTheDocument()
    const group = screen.getByRole('radiogroup', { name: 'Wave counts' })
    expect(group).toHaveAccessibleDescription('Relative likelihood among current counts')
    const radios = screen.getAllByRole('radio')
    expect(radios).toHaveLength(5)
    expect(radios[0]).toHaveAccessibleName(
      /^Count 1, impulse (up|down), wave 3 in progress, subwave 3 of 5, \d+% relative likelihood$/,
    )
    expect(radios[0]).toBeChecked()
    expect(radios[1]).toHaveAccessibleName(/^Count 2, zigzag/)
  })

  it('says there is no level when the invalidation is at or below zero', () => {
    const low = { ...all[0]!, invalidation: { ...all[0]!.invalidation, price: 0 } }
    render(<ScenarioPicker state={state({ highlighted: low })} decimals={2} />)
    expect(screen.getByText(/Inv: no level above zero/)).toBeInTheDocument()
  })

  it('shows the whole count only when asked, not on selection', async () => {
    render(<ScenarioPicker state={state()} decimals={2} />)
    await userEvent.click(screen.getAllByRole('radio')[1]!)
    expect(useWholeCount.getState().request).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Whole count' }))
    expect(useWholeCount.getState().request?.scenario).toBe(all[0])
  })

  it('offers it behind the (i), where a phone has no room beside the chips', async () => {
    render(<ScenarioPicker state={state()} decimals={2} />)
    await userEvent.click(screen.getByRole('button', { name: 'About the bars, and Whole count' }))
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: 'Whole count' }),
    )
    expect(useWholeCount.getState().request?.scenario).toBe(all[0])
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('arrow keys move to the next count and select it', async () => {
    const { rerender } = render(<ScenarioPicker state={state()} decimals={2} />)
    // Past "Whole count" and its hint, which stand on the caption's line before the chips.
    await userEvent.tab()
    await userEvent.tab()
    await userEvent.tab()
    expect(screen.getAllByRole('radio')[0]).toHaveFocus()
    // Held down: Radix moves focus on a timer, and the key must still be down when it does.
    await userEvent.keyboard('{ArrowRight>}')
    await waitFor(() => expect(screen.getAllByRole('radio')[1]).toHaveFocus())
    await userEvent.keyboard('{/ArrowRight}')
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: all[1]!.scenario_id })
    rerender(<ScenarioPicker state={state({ highlighted: all[1]! })} decimals={2} />)
    expect(screen.getAllByRole('radio')[1]).toBeChecked()
  })

  it('clicking the already checked count still selects it', async () => {
    render(<ScenarioPicker state={state()} decimals={2} />)
    await userEvent.click(screen.getAllByRole('radio')[0]!)
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: all[0]!.scenario_id })
  })

  it('adds a sixth chip for a lower-ranked highlighted count', () => {
    render(<ScenarioPicker state={state({ highlighted: all[6]!, extra: all[6]! })} decimals={2} />)
    const radios = screen.getAllByRole('radio')
    expect(radios).toHaveLength(6)
    expect(radios[5]).toBeChecked()
    expect(radios[5]).toHaveAccessibleName(/^Count 7,/)
  })

  it('describes the highlighted count', () => {
    render(<ScenarioPicker state={state()} decimals={2} />)
    expect(screen.getByText(/Inv [\d,.]+/)).toBeInTheDocument()
  })

  it('shows loading, an error with Retry, the 501 message and the empty state', async () => {
    const { rerender } = render(
      <ScenarioPicker state={state({ status: 'pending' })} decimals={2} />,
    )
    expect(screen.getByText('Loading wave counts')).toBeInTheDocument()

    const retry = vi.fn()
    rerender(
      <ScenarioPicker
        state={state({ status: 'error', error: new TypeError('x'), retry })}
        decimals={2}
      />,
    )
    expect(screen.getByText('Wave counts unavailable')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(retry).toHaveBeenCalled()

    rerender(
      <ScenarioPicker
        state={state({ status: 'error', error: new ApiError(501, 'later') })}
        decimals={2}
      />,
    )
    expect(screen.getByText('Wave counts are not available yet')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull()
  })

  describe('with nothing stored', () => {
    const empty = state({ top: [], all: [], shown: [], highlighted: null })
    const view = (instrument: string, runsOn?: string[]) => {
      useUi.setState({ instrument })
      return render(
        <Providers
          seed={(c) => {
            if (runsOn) c.setQueryData(settingsKeys.analysis, { waves: { instruments: runsOn } })
          }}
        >
          <ScenarioPicker state={empty} decimals={2} />
        </Providers>,
      )
    }

    it('says counts are coming on a wave instrument', async () => {
      view('BTCUSDT@binance-spot', ['BTCUSDT@binance-spot'])
      expect(await screen.findByText('No wave counts on 1d yet')).toBeInTheDocument()
    })

    it('says which instrument counts run on, with a way to switch, on any other market', async () => {
      view('ES@cme-continuous', ['BTCUSDT@binance-spot'])
      const link = await screen.findByRole('button', { name: /^BTCUSDT · / })
      expect(screen.getByText(/Wave counts run on/)).toBeInTheDocument()
      await userEvent.click(link)
      expect(useUi.getState().instrument).toBe('BTCUSDT@binance-spot')
    })

    it('falls back to the plain text when the settings are unknown', async () => {
      view('ES@cme-continuous')
      expect(await screen.findByText('No wave counts on 1d yet')).toBeInTheDocument()
    })
  })

  it('puts the explanation of the bars in a popover for phones', async () => {
    render(<ScenarioPicker state={state()} decimals={2} />)
    await userEvent.click(screen.getByRole('button', { name: 'About the bars, and Whole count' }))
    expect(await screen.findByText(/not a probability/)).toBeInTheDocument()
  })
})
