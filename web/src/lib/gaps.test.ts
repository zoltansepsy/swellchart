import { describe, expect, it } from 'vitest'

import { gapStatsPath, gapsPath } from '@/lib/gaps'

describe('gapsPath', () => {
  it('repeats id', () => {
    expect(gapsPath({ id: [7, 9], hidden: 'all' })).toBe('/gaps?id=7&id=9&hidden=all')
  })

  it('is the bare path without parameters', () => {
    expect(gapsPath()).toBe('/gaps')
    expect(gapsPath({})).toBe('/gaps')
  })

  it('repeats the key of a list parameter', () => {
    expect(gapsPath({ kind: ['fvg', 'maintenance'], hidden: 'all', limit: 50 })).toBe(
      '/gaps?kind=fvg&kind=maintenance&hidden=all&limit=50',
    )
  })

  it('leaves out undefined values and empty lists, and keeps a zero offset', () => {
    expect(gapsPath({ instrument: [], tier: undefined, offset: 0 })).toBe('/gaps?offset=0')
  })

  it('encodes values', () => {
    expect(gapsPath({ formed_from: '2026-12-01T00:00:00+01:00' })).toBe(
      '/gaps?formed_from=2026-12-01T00%3A00%3A00%2B01%3A00',
    )
  })
})

describe('gapStatsPath', () => {
  it('writes booleans as text and repeats group_by', () => {
    expect(gapStatsPath({ curve: true, group_by: ['instrument', 'direction'] })).toBe(
      '/gaps/stats?curve=true&group_by=instrument&group_by=direction',
    )
    expect(gapStatsPath({ curve: false })).toBe('/gaps/stats?curve=false')
    expect(gapStatsPath()).toBe('/gaps/stats')
  })

  it('sends size buckets as numbers', () => {
    expect(gapStatsPath({ size_bucket: [0, 2] })).toBe('/gaps/stats?size_bucket=0&size_bucket=2')
  })
})
