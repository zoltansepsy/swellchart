import { describe, expect, it } from 'vitest'

import { likelihoodHint } from './likelihoodHint'

const atMost = (n: number) =>
  `When first shown, at most ${n} of 100 counts had this (2018 to 2024).`

describe('likelihoodHint', () => {
  it.each([
    [0.049, 'Nearly every count passes.'],
    [0.05, atMost(97)],
    [0.058, atMost(93)],
    [0.165, atMost(15)],
    [0.35, atMost(1)],
    [0.45, 'No count had this when first shown from 2018 to 2024: expect few plans or none.'],
    [0.6, 'No count had this when first shown from 2018 to 2024: expect few plans or none.'],
  ])('says what %s lets through', (value, text) => {
    expect(likelihoodHint(value)).toBe(text)
  })

  it('says nothing without a number', () => {
    expect(likelihoodHint(null)).toBeNull()
    expect(likelihoodHint(undefined)).toBeNull()
  })
})
