import { describe, expect, it } from 'vitest'

import { swipeDirection } from '@/features/mtf/swipe'

const at = (x: number, y = 0, t = 0) => ({ x, y, t })

describe('swipeDirection', () => {
  it('goes to the next higher timeframe on a swipe left and the lower on a swipe right', () => {
    expect(swipeDirection(at(300), at(200, 0, 400))).toBe(1)
    expect(swipeDirection(at(200), at(300, 0, 400))).toBe(-1)
  })

  it('needs 48 px when slow', () => {
    expect(swipeDirection(at(100), at(53, 0, 600))).toBe(0)
    expect(swipeDirection(at(100), at(52, 0, 600))).toBe(1)
  })

  it('takes a short fast flick', () => {
    expect(swipeDirection(at(100), at(70, 0, 40))).toBe(1)
    expect(swipeDirection(at(100), at(70, 0, 200))).toBe(0)
    expect(swipeDirection(at(100), at(90, 0, 10))).toBe(0)
  })

  it('ignores a mostly vertical drag', () => {
    expect(swipeDirection(at(100, 0), at(40, 80, 300))).toBe(0)
  })
})
