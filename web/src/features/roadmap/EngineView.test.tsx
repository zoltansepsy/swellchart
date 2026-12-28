import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { RoadMapDetails } from '@/features/roadmap/RoadMapDetails'
import { RoadMapsScreen } from '@/features/roadmap/RoadMapsScreen'
import type { Agreement, ZoneMeasure } from '@/lib/roadMaps'
import { useRoadMapDraft } from '@/stores/roadMapDraft'
import { useUi } from '@/stores/ui'
import { fakeApi, type FakeHandler, type FakeResponse } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { agreements, measures, roadMapList, roadMaps } from '@/test/roadMapFixtures'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(() => {
  resetStores()
  useRoadMapDraft.getState().close()
  useUi.setState({ instrument: 'BTCUSDT@binance-spot' })
})
afterEach(() => vi.unstubAllGlobals())

const AGREEMENT = 'GET /road-maps/1/agreement'

function serve(
  found: Agreement | FakeResponse,
  handlers: Record<string, FakeHandler | FakeResponse> = {},
) {
  return fakeApi({
    'GET /road-maps': [200, roadMapList([roadMaps.waiting])],
    [AGREEMENT]: Array.isArray(found) ? found : [200, found],
    ...handlers,
  })
}

function details() {
  render(
    <Providers>
      <RoadMapDetails id="1" />
    </Providers>,
  )
  return screen.findByRole('region', { name: 'Engine' })
}

const MEASURE = 'GET /zone-measure?instrument=BTCUSDT%40binance-spot&low=31000&high=33000'
const asked = (found: ZoneMeasure): Record<string, FakeResponse> => ({ [MEASURE]: [200, found] })

describe('what the engine says next to the active stage', () => {
  it('lists the agreeing counts with their likelihood and the disagreeing leader', async () => {
    serve(agreements.agreeing)
    const engine = await details()

    expect(
      await within(engine).findByText(/1 of 5 counts agrees, together 46% of the ranking/),
    ).toBeInTheDocument()
    expect(
      within(engine).getByText(/Measured on past counts: 43% reached target 1 \(214 cases\)/),
    ).toBeInTheDocument()
    expect(within(engine).getByText(/Main count \(ranked 1\): Impulse up/)).toBeInTheDocument()
    expect(within(engine).getByText('Disagrees: next move is up')).toBeInTheDocument()
    expect(within(engine).getByText(/not the chance that the road map comes true/)).toBeVisible()
  })

  it('says when nothing agrees, and from when an old analysis is', async () => {
    serve(agreements.disagreeing)
    const engine = await details()

    expect((await within(engine).findAllByText(/1 week candles/)).length).toBeGreaterThan(0)
    expect(within(engine).getAllByText(/None of 5 counts agree/)).toHaveLength(2)
    // Folded away or not, an old analysis says so.
    const old = () => within(engine).getByText(/1 week candles: analysis from .*may be out of date/)
    expect(old()).toBeVisible()
    const toggle = within(engine).getByRole('button', { name: /^What the app’s counts say/ })
    await userEvent.click(toggle)
    expect(within(engine).queryByText(/None of 5 counts agree/)).not.toBeInTheDocument()
    expect(old()).toBeVisible()
    // The choice is remembered: put it back for the tests that follow.
    await userEvent.click(toggle)
    expect(within(engine).getByText(/stops short of the zone/)).toBeInTheDocument()
  })

  it('names the count of rank 1 the same when it agrees', async () => {
    const [first] = agreements.agreeing.timeframes
    const top = { ...first!.agreeing[0]!, rank: 1 }
    serve({
      ...agreements.agreeing,
      timeframes: [{ ...first!, agreeing: [top], leading: null }],
    })
    const engine = await details()

    expect(await within(engine).findByText(/Main count \(ranked 1\)/)).toBeInTheDocument()
    expect(within(engine).queryByText(/Count ranked 1/)).not.toBeInTheDocument()
  })

  it('says when a timeframe has no counts', async () => {
    serve(agreements.noCounts)
    const engine = await details()

    expect(await within(engine).findAllByText(/No counts stored/)).toHaveLength(2)
  })

  it('says when the instrument is not analysed', async () => {
    serve(agreements.notAnalysed)
    const engine = await details()

    expect(
      await within(engine).findByText(
        /Wave counts are for Bitcoin only, so there are none to compare/,
      ),
    ).toBeInTheDocument()
  })

  it.each([roadMaps.done, roadMaps.cancelled])(
    'has nothing to compare on a $status road map',
    async (map) => {
      const calls = fakeApi({ 'GET /road-maps': [200, roadMapList([map])] })
      render(
        <Providers>
          <RoadMapDetails id="1" />
        </Providers>,
      )

      expect(await screen.findByRole('list', { name: 'Stages' })).toBeInTheDocument()
      expect(screen.queryByRole('region', { name: 'Engine' })).not.toBeInTheDocument()
      expect(calls.some((c) => c.path.includes('agreement'))).toBe(false)
    },
  )

  it('waits while the answer is for another stage than the one shown', async () => {
    const calls = serve(agreements.secondStage)
    const engine = await details()
    await vi.waitFor(() => expect(calls.some((c) => c.path.includes('agreement'))).toBe(true))

    expect(await within(engine).findByRole('status', { name: 'Loading counts' })).toBeVisible()
    expect(within(engine).queryByText(/counts agree/)).not.toBeInTheDocument()
  })

  it('says when the levels are those of another market', async () => {
    const other = { ...measures.levels, series: 'BTCUSDT@bybit-perp' }
    serve(agreements.noCounts, asked(other))
    const engine = await details()
    await userEvent.click(within(engine).getByRole('button', { name: 'What is in this zone?' }))

    expect(
      await within(engine).findByText(/Wave targets and swing retracements are those of BTCUSDT/),
    ).toBeInTheDocument()
  })

  it('shows an error with a way to try again', async () => {
    serve([500, { detail: 'Down' }])
    const engine = await details()

    expect(await within(engine).findByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('measures the stage’s zone on demand, naming each source', async () => {
    const calls = serve(agreements.noCounts, asked(measures.levels))
    const engine = await details()
    expect(calls.some((c) => c.path.startsWith('/zone-measure'))).toBe(false)

    await userEvent.click(within(engine).getByRole('button', { name: 'What is in this zone?' }))

    expect(await within(engine).findByText('Price 32,101')).toBeInTheDocument()
    expect(within(engine).getByText(/CME gap: open CME gap of 12 Dec 2022/)).toBeInTheDocument()
    expect(calls.find((c) => c.path.startsWith('/zone-measure'))!.path).toBe(
      '/zone-measure?instrument=BTCUSDT%40binance-spot&low=31000&high=33000',
    )
  })

  it('says plainly that nothing falls in the zone, with the nearest levels', async () => {
    serve(agreements.noCounts, asked(measures.nothing))
    const engine = await details()
    await userEvent.click(within(engine).getByRole('button', { name: 'What is in this zone?' }))

    expect(
      await within(engine).findByText('The app knows no level in 31,000–33,000'),
    ).toBeInTheDocument()
    expect(within(engine).getByText(/Nearest below, 6.5% under: 29,000/)).toBeInTheDocument()
    expect(within(engine).getByText(/Nearest above, 16.4% over/)).toBeInTheDocument()
  })

  it('measures a typed zone in the form, and puts the answer away when it changes', async () => {
    const calls = serve(agreements.noCounts, asked(measures.levels))
    render(
      <Providers path="/road-maps">
        <RoadMapsScreen />
      </Providers>,
    )
    await userEvent.click(await screen.findByRole('button', { name: 'New road map' }))
    const form = screen.getByRole('form')
    const measure = () => within(form).getByRole('button', { name: 'What is in this zone?' })
    expect(measure()).toBeDisabled()
    expect(
      within(form).getByText('Needs a valid price. With two, the lower one goes first.'),
    ).toBeInTheDocument()

    await userEvent.type(within(form).getByLabelText('From price'), '31000')
    await userEvent.type(within(form).getByLabelText('To price'), '33000')
    await userEvent.click(measure())
    expect(await within(form).findByText(/Levels the app knows in/)).toBeInTheDocument()

    await userEvent.type(within(form).getByLabelText('To price'), '0')
    expect(within(form).queryByText(/Levels the app knows in/)).not.toBeInTheDocument()
    expect(calls.filter((c) => c.path.startsWith('/zone-measure'))).toHaveLength(1)
  })
})
