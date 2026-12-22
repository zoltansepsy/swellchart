import { describe, expect, it } from 'vitest'

import { parseCitation } from '@/features/copilot/panel/citations'

const read = (inner: string) =>
  parseCitation(inner)?.map((p) => ('ref' in p ? `${p.ref.kind}:${p.ref.id}` : p.text)) ?? null

describe('parseCitation', () => {
  it.each([
    ['scenario btc-1d-000001', ['scenario:btc-1d-000001']],
    ['gap 4512', ['gap:4512']],
    ['Gap 4520', ['gap:4520']],
    ['plan 1', ['plan:1']],
    [
      'scenario btc-1w-000001, btc-1d-000001, btc-4h-000001',
      ['scenario:btc-1w-000001', 'scenario:btc-1d-000001', 'scenario:btc-4h-000001'],
    ],
    ['scenario btc-1d-000001, gap 4512', ['scenario:btc-1d-000001', 'gap:4512']],
    ['gap 4512, 4520', ['gap:4512', 'gap:4520']],
    [
      'scenario btc-1d-000002, and the matching 1w, 4h and 1h counts',
      ['scenario:btc-1d-000002', ' and the matching 1w', ' 4h and 1h counts'],
    ],
  ])('reads %s', (inner, parts) => expect(read(inner)).toEqual(parts))

  it.each(['removed', 'gap', 'scenario analysis', 'gap fill target', '1, 2', 'see gap 4'])(
    'leaves %s alone',
    (inner) => expect(read(inner)).toBeNull(),
  )
})
