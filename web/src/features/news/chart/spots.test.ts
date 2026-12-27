import { describe, expect, it } from 'vitest'

import type { MarkGroup } from '@/features/news/chart/newsMarks'
import { newsSpots } from '@/features/news/chart/spots'

const group = {
  bar: 3,
  marks: Array.from({ length: 9 }, (_, id) => ({ id })),
} as unknown as MarkGroup
const where = { x: () => 100, size: () => ({ width: 400, height: 300 }) }

describe('newsSpots', () => {
  it('names the headlines, with no bare number to fall back to', () => {
    const [spot] = newsSpots([group], where)
    expect(spot).toMatchObject({ text: '9 news' })
    expect(spot).not.toHaveProperty('short')
    expect(spot).not.toHaveProperty('shortOver')
  })

  it('may stand next to the newest candle on a phone', () => {
    expect(newsSpots([group], { ...where, phone: true })[0]!.atNewest).toBe(true)
    expect(newsSpots([group], where)[0]!.atNewest).toBeUndefined()
  })
})
