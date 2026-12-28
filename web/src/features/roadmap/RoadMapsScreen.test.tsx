import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { RoadMapsScreen } from '@/features/roadmap/RoadMapsScreen'
import type { RoadMap } from '@/lib/roadMaps'
import { useRoadMapDraft } from '@/stores/roadMapDraft'
import { useUi } from '@/stores/ui'
import { fakeApi, type FakeHandler, type FakeResponse } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { roadMapList, roadMaps, seedRoadMaps } from '@/test/roadMapFixtures'
import { hints, unlisted } from '@/test/helpHints'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(() => {
  resetStores()
  useRoadMapDraft.getState().close()
  useUi.setState({ instrument: 'BTCUSDT@binance-spot' })
})
afterEach(() => vi.unstubAllGlobals())

function show(maps: RoadMap[], handlers: Record<string, FakeHandler | FakeResponse> = {}) {
  const calls = fakeApi({ 'GET /road-maps': [200, roadMapList(maps)], ...handlers })
  const view = render(
    <Providers path="/road-maps" seed={(c) => seedRoadMaps(c, maps)}>
      <RoadMapsScreen />
    </Providers>,
  )
  const sent = (method: string) => calls.filter((c) => c.method === method)
  return { ...view, sent }
}

const button = (name: string) => screen.getByRole('button', { name })

async function fillNew() {
  await userEvent.click(button('New road map'))
  await userEvent.type(screen.getByLabelText('Name'), 'Crash')
  await userEvent.type(screen.getByLabelText('To price'), '33000')
  await userEvent.type(screen.getByLabelText('From price'), '31000')
}

describe('RoadMapsScreen', () => {
  it('lists every word it has a hint for in the help panel', async () => {
    show([roadMaps.waiting])
    for (const fold of screen.queryAllByRole('button', { expanded: false })) {
      fireEvent.click(fold)
    }
    await userEvent.keyboard('{Escape}')
    expect(hints().length).toBeGreaterThan(0)
    expect(unlisted('road-maps')).toEqual([])
  })

  it('says there are none', () => {
    show([])
    expect(screen.getByText('You have no road map')).toBeInTheDocument()
  })

  it('creates a road map with a key, and closes the form', async () => {
    const { sent } = show([], { 'POST /road-maps': [201, roadMaps.waiting] })
    await fillNew()
    await userEvent.click(button('Save road map'))
    await waitFor(() => expect(useRoadMapDraft.getState().form).toBeNull())
    const [post] = sent('POST')
    expect(post!.path).toMatch(/^\/road-maps\?key=.+/)
    expect(post!.body).toMatchObject({
      name: 'Crash',
      instrument: 'BTCUSDT@binance-spot',
      reversal: 0.1,
      stages: [{ direction: 'down', low: 31_000, high: 33_000 }],
    })
  })

  it('keeps the form and what was typed when the server refuses', async () => {
    show([], {
      'POST /road-maps': [422, { detail: { code: 'stage', message: 'Stage 1 is wrong' } }],
    })
    await fillNew()
    await userEvent.click(button('Save road map'))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.getByLabelText('Name')).toHaveValue('Crash')
  })

  it('marks what is wrong and sends nothing', async () => {
    const { sent } = show([])
    await userEvent.click(button('New road map'))
    await userEvent.click(button('Save road map'))
    expect(screen.getByText('Give the road map a name')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByLabelText('Name')).toHaveFocus())
    expect(sent('POST')).toEqual([])
  })

  it('keeps the draft when the screen goes away', async () => {
    const first = show([])
    await userEvent.click(button('New road map'))
    await userEvent.type(screen.getByLabelText('Name'), 'Half')
    first.unmount()
    show([])
    expect(screen.getByLabelText('Name')).toHaveValue('Half')
  })

  it('edits with the revision and the numbers the stages had', async () => {
    const { sent } = show([roadMaps.waiting], {
      'PUT /road-maps/1': [200, { ...roadMaps.waiting, revision: 2 }],
    })
    await userEvent.click(button('Edit'))
    await userEvent.click(button('Remove stage 4'))
    await userEvent.click(button('Save road map'))
    await waitFor(() => expect(sent('PUT')).toHaveLength(1))
    const body = sent('PUT')[0]!.body as { revision: number; stages: { was: number }[] }
    expect(body.revision).toBe(1)
    expect(body.stages.map((s) => s.was)).toEqual([1, 2, 3])
  })

  it('offers a reload after another device saved first', async () => {
    const theirs = { ...roadMaps.waiting, name: 'Theirs', revision: 2 }
    show([roadMaps.waiting], {
      'PUT /road-maps/1': [409, { detail: { code: 'revision', message: 'Saved elsewhere' } }],
      'GET /road-maps': [200, roadMapList([theirs])],
    })
    await userEvent.click(button('Edit'))
    await userEvent.click(button('Save road map'))
    await userEvent.click(await screen.findByRole('button', { name: 'Reload it' }))
    await waitFor(() => expect(screen.getByLabelText('Name')).toHaveValue('Theirs'))
    expect(useRoadMapDraft.getState().form?.revision).toBe(2)
  })

  it('marks a stage done and steps back', async () => {
    const { sent } = show([roadMaps.waiting], {
      'PUT /road-maps/1/stage': ({ body }) => [
        200,
        (body as { stage: number }).stage === 2 ? roadMaps.second : roadMaps.waiting,
      ],
      'GET /road-maps': [200, roadMapList([roadMaps.second])],
    })
    await userEvent.click(button('Mark stage done'))
    await userEvent.click(await screen.findByRole('button', { name: 'Step back' }))
    await waitFor(() =>
      expect(sent('PUT').map((c) => c.body)).toEqual([{ stage: 2 }, { stage: 1 }]),
    )
  })

  it('deletes after asking', async () => {
    const { sent } = show([roadMaps.waiting], {
      'DELETE /road-maps/1': [204],
      'GET /road-maps': [200, roadMapList([])],
    })
    await userEvent.click(button('Delete'))
    expect(sent('DELETE')).toEqual([])
    const dialog = screen.getByRole('alertdialog')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete road map' }))
    expect(await screen.findByText('You have no road map')).toBeInTheDocument()
  })

  /** An answer that waits until it is given. */
  function held() {
    let answer: (response: FakeResponse) => void = () => {}
    const response = new Promise<FakeResponse>((resolve) => (answer = resolve))
    return { handler: () => response, answer: (r: FakeResponse) => answer(r) }
  }

  const other: RoadMap = { ...roadMaps.waiting, id: 2, name: 'Other' }
  const editOf = (name: string) =>
    within(screen.getByRole('article', { name })).getByRole('button', { name: 'Edit' })

  const reused = { detail: { code: 'key', message: 'Already saved', id: 1 } }

  it('turns a correction of a road map already stored into an edit of it', async () => {
    const { sent } = show([], {
      'POST /road-maps': [409, reused],
      'GET /road-maps': [200, roadMapList([roadMaps.waiting])],
      'PUT /road-maps/1': [200, { ...roadMaps.waiting, revision: 2 }],
    })
    await fillNew()
    await userEvent.click(button('Save road map'))
    expect(await screen.findByRole('heading', { name: 'Edit road map' })).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Already saved')
    expect(screen.getByLabelText('Name')).toHaveValue('Crash')
    await userEvent.click(button('Save road map'))
    await waitFor(() => expect(useRoadMapDraft.getState().form).toBeNull())
    expect(sent('POST')).toHaveLength(1)
    expect(sent('PUT')[0]!.body).toMatchObject({
      name: 'Crash',
      revision: 1,
      stages: [{ was: 1 }],
    })
  })

  const ON_BTC = /Already saved for BTCUSDT · Binance spot\. The instrument cannot be changed/

  /** The instrument is changed to the Bybit perpetual. */
  async function choosePerp() {
    await userEvent.click(screen.getByRole('combobox', { name: 'Market' }))
    await userEvent.click(screen.getByRole('option', { name: 'BTCUSDT · Bybit perp' }))
  }

  it('says that a corrected instrument cannot be taken into the stored road map', async () => {
    show([], {
      'POST /road-maps': [409, reused],
      'GET /road-maps': [200, roadMapList([roadMaps.waiting])],
    })
    await fillNew()
    await choosePerp()
    await userEvent.click(button('Save road map'))
    expect(await screen.findByRole('alert')).toHaveTextContent(ON_BTC)
    expect(screen.getAllByRole('alert')).toHaveLength(1)
  })

  it('says so too for an instrument changed while the save was running', async () => {
    const post = held()
    show([], {
      'POST /road-maps': post.handler,
      'GET /road-maps': [200, roadMapList([roadMaps.waiting])],
    })
    await fillNew()
    await userEvent.click(button('Save road map'))
    await choosePerp()
    post.answer([201, roadMaps.waiting])
    expect(await screen.findByRole('alert')).toHaveTextContent(ON_BTC)
  })

  it('reports an edit made elsewhere since the create, rather than write over it', async () => {
    const theirs = { ...roadMaps.waiting, name: 'Theirs', revision: 4 }
    const { sent } = show([], {
      'POST /road-maps': [409, reused],
      'GET /road-maps': [200, roadMapList([theirs])],
      'PUT /road-maps/1': [409, { detail: { code: 'revision', message: 'Saved elsewhere' } }],
    })
    await fillNew()
    await userEvent.click(button('Save road map'))
    await screen.findByRole('heading', { name: 'Edit road map' })
    await userEvent.click(button('Save road map'))
    expect(await screen.findByRole('button', { name: 'Reload it' })).toBeInTheDocument()
    expect(sent('PUT')[0]!.body).toMatchObject({ revision: 1 })
  })

  it('stays usable when the stored road map cannot be read', async () => {
    let reads = 0
    show([], {
      'POST /road-maps': [409, reused],
      'GET /road-maps': () =>
        reads++ ? [200, roadMapList([roadMaps.waiting])] : [500, { detail: 'Down' }],
    })
    await fillNew()
    await userEvent.click(button('Save road map'))
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded')
    expect(screen.getByLabelText('Name')).toHaveValue('Crash')
    await userEvent.click(button('Save road map'))
    expect(await screen.findByRole('heading', { name: 'Edit road map' })).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Already saved')
    expect(screen.queryByText(/could not be loaded/)).toBeNull()
  })

  it.each([
    ['another road map', 'Edit'],
    ['a new road map', 'New road map'],
  ])('lets a slow reload leave %s alone', async (_, then) => {
    const read = held()
    show([other, roadMaps.waiting], {
      'PUT /road-maps/1': [409, { detail: { code: 'revision', message: 'Saved elsewhere' } }],
      'GET /road-maps': read.handler,
    })
    await userEvent.click(editOf('Crash and recovery'))
    await userEvent.click(button('Save road map'))
    await userEvent.click(await screen.findByRole('button', { name: 'Reload it' }))
    if (then === 'Edit') await userEvent.click(editOf('Other'))
    else {
      await userEvent.click(button('Cancel'))
      await userEvent.click(button('New road map'))
      await userEvent.type(screen.getByLabelText('Name'), 'Typed')
    }
    const opened = useRoadMapDraft.getState().form
    read.answer([200, roadMapList([other, { ...roadMaps.waiting, name: 'Theirs' }])])
    expect(await screen.findByRole('article', { name: 'Theirs' })).toBeInTheDocument()
    expect(useRoadMapDraft.getState().form).toBe(opened)
  })

  it('closes the form for a save answered after the screen has gone', async () => {
    const post = held()
    const view = show([], { 'POST /road-maps': post.handler })
    await fillNew()
    await userEvent.click(button('Save road map'))
    view.unmount()
    post.answer([201, roadMaps.waiting])
    await waitFor(() => expect(useRoadMapDraft.getState().form).toBeNull())
  })

  it('leaves another form alone when an earlier save is answered', async () => {
    const post = held()
    show([], {
      'POST /road-maps': post.handler,
      'GET /road-maps': [200, roadMapList([roadMaps.waiting])],
    })
    await fillNew()
    await userEvent.click(button('Save road map'))
    await userEvent.click(button('Cancel'))
    await userEvent.click(button('New road map'))
    post.answer([201, roadMaps.waiting])
    expect(await screen.findByRole('article', { name: 'Crash and recovery' })).toBeInTheDocument()
    expect(useRoadMapDraft.getState().form).toMatchObject({ id: null })
  })

  it('saves again with the new revision what was typed while saving', async () => {
    const put = held()
    let answers = 0
    const { sent } = show([roadMaps.waiting], {
      'PUT /road-maps/1': () =>
        answers++ ? [200, { ...roadMaps.waiting, revision: 3 }] : put.handler(),
    })
    await userEvent.click(button('Edit'))
    await userEvent.click(button('Save road map'))
    await userEvent.type(screen.getByLabelText('Name'), ' again')
    put.answer([200, { ...roadMaps.waiting, revision: 2 }])
    await waitFor(() => expect(useRoadMapDraft.getState().form?.revision).toBe(2))
    await userEvent.click(button('Save road map'))
    await waitFor(() => expect(useRoadMapDraft.getState().form).toBeNull())
    expect(sent('PUT')[1]!.body).toMatchObject({
      name: 'Crash and recovery again',
      revision: 2,
    })
  })

  it('asks before another road map replaces a form with changes', async () => {
    show([other, roadMaps.waiting])
    await userEvent.click(button('New road map'))
    await userEvent.type(screen.getByLabelText('Name'), 'Half')
    await userEvent.click(editOf('Other'))
    await userEvent.click(button('Keep it'))
    expect(screen.getByLabelText('Name')).toHaveValue('Half')
    await userEvent.click(editOf('Other'))
    await userEvent.click(button('Discard and edit'))
    expect(screen.getByLabelText('Name')).toHaveValue('Other')
    // Nothing was changed in this one: no question.
    await userEvent.click(editOf('Crash and recovery'))
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(screen.getByLabelText('Name')).toHaveValue('Crash and recovery')
  })

  it('does not carry a refused save over to another form', async () => {
    show([other, roadMaps.waiting], {
      'PUT /road-maps/1': [409, { detail: { code: 'revision', message: 'Saved elsewhere' } }],
    })
    await userEvent.click(editOf('Crash and recovery'))
    await userEvent.click(button('Save road map'))
    expect(await screen.findByRole('button', { name: 'Reload it' })).toBeInTheDocument()
    await userEvent.click(editOf('Other'))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('calls no stage of a cancelled road map running or still to come', () => {
    const [first, ...rest] = roadMaps.cancelled.stages
    const cancelled: RoadMap = {
      ...roadMaps.cancelled,
      stages: [{ ...first!, done_at: '2026-09-14T10:00:00Z', done_by: 'manual' }, ...rest],
    }
    show([cancelled])
    const list = screen.getByRole('list', { name: 'Stages' })
    expect(within(list).getAllByText(/Not done\./)).toHaveLength(3)
    expect(list).toHaveTextContent('Planned: Jan–Mar 2027. Done by hand.')
    expect(list).not.toHaveTextContent(/still to come|running now/i)
  })

  it('writes each stage’s planned dates and state as sentences', () => {
    show([roadMaps.waiting])
    const list = screen.getByRole('list', { name: 'Stages' })
    expect(list).toHaveTextContent('Planned: Jan–Mar 2027. Running now.')
    expect(list).toHaveTextContent('Still to come.')
  })

  it('gives both cancel prices their hint', async () => {
    show([])
    await userEvent.click(button('New road map'))
    expect(screen.getAllByRole('button', { name: /What is .*Cancel/i })).toHaveLength(2)
  })

  it('follows again with every stage done when none is left to follow', async () => {
    const [first] = roadMaps.second.stages
    const cancelled: RoadMap = { ...roadMaps.cancelled, stages: [first!] }
    const { sent } = show([cancelled], {
      'PUT /road-maps/1/stage': [200, { ...roadMaps.done, stages: [first!] }],
    })
    await userEvent.click(button('Follow again'))
    await waitFor(() => expect(sent('PUT')[0]?.body).toEqual({ stage: 2 }))
  })
})
