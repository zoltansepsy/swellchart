import { describe, expect, it } from 'vitest'

import { maxTagCount, selectTags } from '@/features/chart/overlays/priceTags'
import type { PriceTag } from '@/features/chart/overlays/types'

const fmt = (p: number) => p.toFixed(2)
const tag = (id: string, price: number, priority: number, label?: string): PriceTag => ({
  id,
  price,
  priority,
  tone: 'target',
  label,
})

describe('selectTags', () => {
  it('is empty without tags or room', () => {
    expect(selectTags([], 5, 100, fmt)).toEqual([])
    expect(selectTags([tag('a', 1, 1)], 0, 100, fmt)).toEqual([])
  })

  it('merges equal formatted prices into one tag', () => {
    const out = selectTags(
      [tag('t1', 96150, 20, 'T1'), tag('gap', 96150.001, 30, 'Gap'), tag('x', 100, 1)],
      5,
      100,
      fmt,
    )
    expect(out).toHaveLength(2)
    expect(out[0]).toMatchObject({ label: 'Gap · T1', priority: 30, id: 'gap+t1' })
  })

  it('orders by priority, then by distance to the current price', () => {
    const out = selectTags(
      [tag('far', 200, 20), tag('near', 110, 20), tag('top', 500, 40), tag('low', 101, 10)],
      10,
      100,
      fmt,
    )
    expect(out.map((t) => t.id)).toEqual(['top', 'near', 'far', 'low'])
  })

  it('caps the count', () => {
    const tags = [1, 2, 3, 4].map((n) => tag(`t${n}`, n * 10, n))
    expect(selectTags(tags, 2, 0, fmt).map((t) => t.id)).toEqual(['t4', 't3'])
  })
})

describe('maxTagCount', () => {
  it('leaves room for the current price label', () => {
    expect(maxTagCount(400)).toBe(19)
    expect(maxTagCount(10)).toBe(0)
  })
})
