import { beforeEach, describe, expect, it } from 'vitest'

import { useJournalDrafts } from '@/stores/journalDrafts'
import { resetStores } from '@/test/fixtures'

const store = () => useJournalDrafts.getState()
const sent = { content: 'x', key: 'key-1' }

function sending() {
  store().start(101, 'note', 'proposed')
  store().edit(101, { notes: 'half written', sent, sending: true })
}

beforeEach(resetStores)

describe('journal drafts', () => {
  it('keeps the drafts of two plans apart', () => {
    store().start(101, 'note', 'proposed')
    store().start(102, 'exit', 'taken')
    store().edit(101, { notes: 'one' })
    expect(store().drafts[101]).toMatchObject({ mode: 'note', notes: 'one' })
    expect(store().drafts[102]).toMatchObject({ mode: 'exit', notes: '' })
    store().drop(101)
    expect(Object.keys(store().drafts)).toEqual(['102'])
  })

  it('creates nothing when there is no draft to edit', () => {
    store().edit(101, { notes: 'late' })
    expect(store().drafts).toEqual({})
  })

  it('ignores the answer to another entry', () => {
    sending()
    const before = store().drafts
    store().settle(101, 'key-0')
    store().settle(101, 'key-0', new Error('lost'))
    expect(store().drafts).toBe(before)
  })

  it('removes the draft when its entry is saved', () => {
    sending()
    store().settle(101, 'key-1')
    expect(store().drafts).toEqual({})
  })

  it('unlocks a failed draft and keeps its text and key', () => {
    sending()
    const error = new Error('lost')
    store().settle(101, 'key-1', error)
    expect(store().drafts[101]).toMatchObject({
      notes: 'half written',
      sent,
      sending: false,
      error,
    })
  })

  it.each([undefined, new Error('lost')])(
    'stays empty when an answer (%s) comes after a reset',
    (error) => {
      sending()
      store().reset()
      store().settle(101, 'key-1', error)
      expect(store().drafts).toEqual({})
    },
  )

  it('puts nothing in browser storage', () => {
    sending()
    expect(JSON.stringify([{ ...localStorage }, { ...sessionStorage }])).not.toContain(
      'half written',
    )
  })
})
