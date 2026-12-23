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
    ['gap 4512, gap 4520', ['gap:4512', 'gap:4520']],
    ['gap 4512, 4520', ['gap:4512', ' 4520']],
    ['plan 17, 950', ['plan:17', ' 950']],
    ['gap 4512, btc-1d-000001', ['gap:4512', ' btc-1d-000001']],
    [
      'scenario btc-1d-000002, and the matching 1w, 4h and 1h counts',
      ['scenario:btc-1d-000002', ' and the matching 1w', ' 4h and 1h counts'],
    ],
    ['gap 4512, fill target 91,250', ['gap:4512', ' fill target 91,250']],
    ['gap 4512, 102,600–102,900', ['gap:4512', ' 102,600–102,900']],
    ['plan 17, entry 103,800, stop 99,900', ['plan:17', ' entry 103,800', ' stop 99,900']],
    ['scenario btc-1d-000001, 93,000-98,500', ['scenario:btc-1d-000001', ' 93,000-98,500']],
    ['gap 4512, 250, fill target', ['gap:4512', ' 250', ' fill target']],
    ['gap 4512, above, plan 3', ['gap:4512', ' above', 'plan:3']],
  ])('reads %s', (inner, parts) => expect(read(inner)).toEqual(parts))

  it.each([
    'removed',
    'gap',
    'scenario analysis',
    'gap fill target',
    '1, 2',
    'see gap 4',
    'gap 45x2',
    'gap 102,600',
    'gap 4512,4520',
    'scenario mid-2025',
    'scenario s-9',
  ])('leaves %s alone', (inner) => expect(read(inner)).toBeNull())
})
