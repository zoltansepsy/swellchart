import { render, screen, waitFor } from '@testing-library/react'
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
  it('names the ranking and each chip in plain words', () => {
    render(<ScenarioPicker state={state()} />)
    expect(screen.getByText('Wave counts, ranked')).toBeInTheDocument()
    const group = screen.getByRole('radiogroup', { name: 'Wave counts' })
    expect(group).toHaveAccessibleDescription('A ranking, not a probability')
    const radios = screen.getAllByRole('radio')
    expect(radios).toHaveLength(5)
    expect(radios[0]).toHaveAccessibleName(
      /^Count 1, impulse (up|down), wave 3 in progress, subwave 3 of 5, \d+% relative likelihood$/,
    )
    expect(radios[0]).toBeChecked()
    expect(radios[0]).toHaveTextContent(/Count 1 \d+%/)
    expect(radios[1]).toHaveAccessibleName(/^Count 2, zigzag/)
  })

  it('shows the whole count only when asked, not on selection', async () => {
    render(<ScenarioPicker state={state()} />)
    await userEvent.click(screen.getAllByRole('radio')[1]!)
    expect(useWholeCount.getState().request).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Whole count' }))
    expect(useWholeCount.getState().request?.scenario).toBe(all[0])
  })

  it('arrow keys move to the next count and select it', async () => {
    const { rerender } = render(<ScenarioPicker state={state()} />)
    // Past the hint beside the row's name.
    await userEvent.tab()
    await userEvent.tab()
    expect(screen.getAllByRole('radio')[0]).toHaveFocus()
    // Held down: Radix moves focus on a timer, and the key must still be down when it does.
    await userEvent.keyboard('{ArrowRight>}')
    await waitFor(() => expect(screen.getAllByRole('radio')[1]).toHaveFocus())
    await userEvent.keyboard('{/ArrowRight}')
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: all[1]!.scenario_id })
    rerender(<ScenarioPicker state={state({ highlighted: all[1]! })} />)
    expect(screen.getAllByRole('radio')[1]).toBeChecked()
  })

  it('clicking the already checked count still selects it', async () => {
    render(<ScenarioPicker state={state()} />)
    await userEvent.click(screen.getAllByRole('radio')[0]!)
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: all[0]!.scenario_id })
  })

  it('adds a sixth chip for a lower-ranked highlighted count', () => {
    render(<ScenarioPicker state={state({ highlighted: all[6]!, extra: all[6]! })} />)
    const radios = screen.getAllByRole('radio')
    expect(radios).toHaveLength(6)
    expect(radios[5]).toBeChecked()
    expect(radios[5]).toHaveAccessibleName(/^Count 7,/)
  })

  it('says when the counts are switched off, with the way back', async () => {
    useUi.setState({ showScenarios: false })
    render(<ScenarioPicker state={state()} off />)
    await userEvent.click(screen.getByRole('button', { name: 'Show them' }))
    expect(useUi.getState().showScenarios).toBe(true)
  })

  it('shows loading, an error with Retry, the 501 message and the empty state', async () => {
    const { rerender } = render(<ScenarioPicker state={state({ status: 'pending' })} />)
    expect(screen.getByText('Loading wave counts')).toBeInTheDocument()

    const retry = vi.fn()
    rerender(
      <ScenarioPicker state={state({ status: 'error', error: new TypeError('x'), retry })} />,
    )
    expect(screen.getByText('Wave counts unavailable')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(retry).toHaveBeenCalled()

    rerender(
      <ScenarioPicker state={state({ status: 'error', error: new ApiError(501, 'later') })} />,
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
          <ScenarioPicker state={empty} />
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
      expect(screen.getByText(/Wave counts are for Bitcoin only\. Open/)).toBeInTheDocument()
      await userEvent.click(link)
      expect(useUi.getState().instrument).toBe('BTCUSDT@binance-spot')
    })

    it('names the series on a Bitcoin market without counts, as before', async () => {
      view('BTCUSDT@bybit-perp', ['BTCUSDT@binance-spot'])
      expect(await screen.findByText(/Wave counts run on/)).toBeInTheDocument()
    })

    it('falls back to the plain text when the settings are unknown', async () => {
      view('BTCUSDT@bybit-perp')
      expect(await screen.findByText('No wave counts on 1d yet')).toBeInTheDocument()
    })

    it('says for another coin that the counts are for Bitcoin only, settings or not', async () => {
      view('ETHUSDT@binance-spot')
      expect(await screen.findByText('Wave counts are for Bitcoin only.')).toBeInTheDocument()
    })
  })
})
