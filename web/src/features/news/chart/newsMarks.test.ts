import { describe, expect, it } from 'vitest'

import { barsPerCell, groupMarks, MIN_SPACING, newsSummary } from '@/features/news/chart/newsMarks'
import { mark, newsMarks } from '@/test/newsFixtures'

const STEP = 900
const start = Date.parse('2026-12-21T00:00:00Z') / 1000
const iso = (seconds: number) => new Date(seconds * 1000).toISOString()
/** 100 marks at uneven times, newest first. */
const marks = Array.from({ length: 100 }, (_, i) => mark(100 - i, iso(start - i * i * 61)))

const barOf = (seconds: number) => Math.floor((seconds - start) / STEP)

const groups = (spacing: number, all = marks) =>
  groupMarks(all, barsPerCell(spacing) * STEP, spacing, barOf)

describe('barsPerCell', () => {
  it('is the smallest power of two that is wide enough', () => {
    expect([80, 64, 32, 31, 14, 0.5].map(barsPerCell)).toEqual([1, 1, 2, 4, 8, 128])
  })
})

describe('groupMarks', () => {
  it.each([0.5, 3, 3.5, 7, 12, 14, 28, 30])(
    'at %d px a bar, keeps glyphs apart and loses nothing',
    (px) => {
      const found = groups(px)
      expect(found.flatMap((g) => g.marks)).toEqual(marks)
      for (let i = 1; i < found.length; i++)
        expect((found[i - 1]!.bar - found[i]!.bar) * px).toBeGreaterThanOrEqual(MIN_SPACING)
    },
  )

  it('leaves the far older groups as they are when a mark arrives', () => {
    const newer = mark(101, iso(start + 40 * STEP))
    const ids = (all: typeof marks) => groups(6, all).map((g) => g.marks.map((m) => m.id))
    expect(ids([newer, ...marks]).slice(1)).toEqual(ids(marks))
  })

  it('puts a glyph at its newest mark’s bar, never before any of its marks', () => {
    for (const group of groups(6))
      for (const m of group.marks)
        expect(group.bar).toBeGreaterThanOrEqual(barOf(Date.parse(m.at) / 1000))
  })

  it('parts two marks at a bar’s edge, when bars are wide enough', () => {
    const at = [start + STEP, start + STEP - 1].map((s, i) => mark(i, iso(s)))
    expect(groups(70, at)).toHaveLength(2)
    expect(groups(70, [at[1]!, mark(9, iso(start))])).toHaveLength(1)
  })

  it('leaves out a mark that has no place', () => {
    expect(groupMarks(marks, STEP, 7, () => null)).toEqual([])
  })
})

describe('newsSummary', () => {
  it('says how many, since when and the newest', () => {
    expect(newsSummary(newsMarks())).toMatch(
      /^News marks: 6 since .+, the newest from CoinDesk at .+\.$/,
    )
    expect(newsSummary(newsMarks({ official_only: true, marks: [] }))).toMatch(
      /^News marks, official sources only: none since /,
    )
    expect(newsSummary(newsMarks({ since: null, marks: [] }))).toBeNull()
  })
})
