import { describe, expect, it } from 'vitest'

import { likelihoodHint } from './likelihoodHint'

const atMost = (n: number) => `At most ${n} of 100 counts reached this from 2018 to 2024.`

describe('likelihoodHint', () => {
  it.each([
    [0.049, 'Nearly every count passes.'],
    [0.05, atMost(95)],
    [0.058, atMost(83)],
    [0.165, 'No count reached this from 2018 to 2024: with this value you get no plans.'],
    [0.35, 'No count reached this from 2018 to 2024: with this value you get no plans.'],
  ])('says what %s lets through', (value, text) => {
    expect(likelihoodHint(value)).toBe(text)
  })

  it('says nothing without a number', () => {
    expect(likelihoodHint(null)).toBeNull()
    expect(likelihoodHint(undefined)).toBeNull()
  })
})
