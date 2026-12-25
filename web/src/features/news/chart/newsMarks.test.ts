import { describe, expect, it } from 'vitest'

import { barsPerCell, groupMarks, MIN_SPACING, newsSummary } from '@/features/news/chart/newsMarks'
import { mark, newsMarks } from '@/test/newsFixtures'

const STEP = 900
const start = Date.parse('2026-12-21T00:00:00Z') / 1000
const iso = (seconds: number) => new Date(seconds * 1000).toISOString()
/** 100 marks at uneven times, newest first. */
const marks = Array.from({ length: 100 }, (_, i) => mark(100 - i, iso(start - i * i * 61)))

/** Every bar as wide as `spacing`, the view scrolled by `offset` pixels. */
const scale = (spacing: number, offset: number) => (seconds: number) =>
  Math.floor((seconds - start) / STEP) * spacing + offset

const groups = (spacing: number, offset = 0, all = marks) =>
  groupMarks(all, barsPerCell(spacing) * STEP, scale(spacing, offset))

describe('barsPerCell', () => {
  it('is the smallest power of two that is wide enough', () => {
    expect([40, 28, 14, 13, 6, 0.5].map(barsPerCell)).toEqual([1, 1, 2, 4, 8, 64])
  })
})

describe('groupMarks', () => {
  it.each([0.5, 3, 7, 12, 30])('at %d px a bar, keeps glyphs apart and loses nothing', (px) => {
    const found = groups(px)
    expect(found.flatMap((g) => g.marks)).toEqual(marks)
    for (let i = 1; i < found.length; i++)
      expect(found[i - 1]!.x - found[i]!.x).toBeGreaterThanOrEqual(MIN_SPACING)
  })

  it('groups the same however the chart is scrolled', () => {
    const ids = (offset: number) => groups(6, offset).map((g) => g.marks.map((m) => m.id))
    expect(ids(-5000.3)).toEqual(ids(0))
    expect(ids(777)).toEqual(ids(0))
  })

  it('leaves the older groups as they are when a mark arrives', () => {
    const newer = mark(101, iso(start + 40 * STEP))
    const ids = (all: typeof marks) => groups(6, 0, all).map((g) => g.marks.map((m) => m.id))
    expect(ids([newer, ...marks]).slice(1)).toEqual(ids(marks))
  })

  it('puts a glyph at its newest mark’s bar, never before any of its marks', () => {
    for (const group of groups(6))
      for (const m of group.marks)
        expect(group.x).toBeGreaterThanOrEqual(scale(6, 0)(Date.parse(m.at) / 1000))
  })

  it('parts two marks at a bar’s edge, when bars are wide enough', () => {
    const at = [start + STEP, start + STEP - 1].map((s, i) => mark(i, iso(s)))
    expect(groups(30, 0, at)).toHaveLength(2)
    expect(groups(30, 0, [at[1]!, mark(9, iso(start))])).toHaveLength(1)
  })

  it('leaves out a mark that has no place', () => {
    expect(groupMarks(marks, STEP, () => null)).toEqual([])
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
