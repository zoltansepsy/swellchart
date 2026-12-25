import { beforeEach, describe, expect, it } from 'vitest'

import { emptyDraft } from '@/features/roadmap/draft'
import { useRoadMapDraft } from '@/stores/roadMapDraft'

const form = {
  id: null,
  revision: 0,
  key: 'k',
  draft: emptyDraft('BTCUSDT@binance-spot', 0.1),
  problems: {},
}

describe('the open road map form', () => {
  beforeEach(() => useRoadMapDraft.getState().close())

  it('opens, changes and closes', () => {
    useRoadMapDraft.getState().open(form)
    useRoadMapDraft.getState().change({ problems: { name: 'Give the road map a name' } })
    expect(useRoadMapDraft.getState().form).toMatchObject({
      key: 'k',
      problems: { name: 'Give the road map a name' },
    })
    useRoadMapDraft.getState().close()
    expect(useRoadMapDraft.getState().form).toBeNull()
  })

  it('has nothing to change while no form is open', () => {
    useRoadMapDraft.getState().change({ revision: 3 })
    expect(useRoadMapDraft.getState().form).toBeNull()
  })
})
