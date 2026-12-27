import type { UTCTimestamp } from 'lightweight-charts'
import { describe, expect, it } from 'vitest'

import {
  barOpen,
  cmeBands,
  describeBand,
  fvgBands,
  fvgSummary,
  gapSummary,
  nearestOpen,
} from '@/features/gaps/chart/model'
import { fixtureGap } from '@/test/gapFixtures'

const t = (iso: string) => Math.floor(Date.parse(iso) / 1000)

describe('barOpen', () => {
  it('floors to the UTC grid', () => {
    expect(barOpen(t('2026-12-14T23:01:00Z'), '15m')).toBe(t('2026-12-14T23:00:00Z'))
    expect(barOpen(t('2026-12-14T23:01:00Z'), '1h')).toBe(t('2026-12-14T23:00:00Z'))
    expect(barOpen(t('2026-12-14T23:01:00Z'), '4h')).toBe(t('2026-12-14T20:00:00Z'))
    expect(barOpen(t('2026-12-14T23:01:00Z'), '1d')).toBe(t('2026-12-14T00:00:00Z'))
  })

  it('keeps a time that is already a bar open', () => {
    expect(barOpen(t('2026-12-14T20:00:00Z'), '4h')).toBe(t('2026-12-14T20:00:00Z'))
  })

  it('aligns weeks to Monday', () => {
    // Sunday 23:01 UTC belongs to the week that opened the Monday before.
    expect(barOpen(t('2026-12-13T23:01:00Z'), '1w')).toBe(t('2026-12-07T00:00:00Z'))
    expect(barOpen(t('2026-12-14T00:00:00Z'), '1w')).toBe(t('2026-12-14T00:00:00Z'))
    expect(barOpen(t('2026-12-14T00:00:00Z') - 1, '1w')).toBe(t('2026-12-07T00:00:00Z'))
  })
})

describe('cmeBands', () => {
  const opts = { tf: '1h' as const, approximate: false, decimals: 2, timeZone: 'UTC' }

  it('runs an open gap to the right edge', () => {
    const [b] = cmeBands([fixtureGap({ id: 5 })], opts)
    expect(b).toMatchObject({
      id: 'gap:5',
      gapId: 5,
      from: t('2026-12-14T23:00:00Z'),
      to: null,
      low: 96_150,
      high: 97_400,
      target: 96_150,
      style: 'open',
      approximate: false,
    })
    expect(b!.label).toBe('CME gap 14 Dec, 96,150.00, 0% filled')
    expect(b!.shortLabel).toBe('CME gap 14 Dec, 0% filled')
  })

  it('ends a filled gap at the bar of its fill', () => {
    const [b] = cmeBands(
      [fixtureGap({ status: 'filled', fill_pct: 1, filled_at: '2026-12-16T10:30:00Z' })],
      opts,
    )
    expect(b).toMatchObject({ to: t('2026-12-16T10:00:00Z'), style: 'filled' })
  })

  it('styles minor gaps and names their kind', () => {
    const [b] = cmeBands([fixtureGap({ kind: 'maintenance', tier: 'minor' })], opts)
    expect(b!.style).toBe('minor')
    expect(b!.label.startsWith('CME daily gap')).toBe(true)
  })

  it('skips untracked gaps and gaps without a direction or zone', () => {
    expect(
      cmeBands(
        [
          fixtureGap({ id: 1, tracked: false }),
          fixtureGap({ id: 2, direction: null }),
          fixtureGap({ id: 3, zone_low: null }),
        ],
        opts,
      ),
    ).toEqual([])
  })

  it('draws approximate bands at the spot equivalent, marked ≈', () => {
    const [b] = cmeBands([fixtureGap()], { ...opts, approximate: true })
    expect(b).toMatchObject({ low: 95_980.4, high: 97_230.4, target: 95_980.4, approximate: true })
    expect(b!.label).toContain('≈95,980.40')
  })

  it('skips an approximate band without a spot equivalent or zone', () => {
    const none = fixtureGap({ id: 1, spot_equivalent: null })
    const half = fixtureGap({
      id: 2,
      spot_equivalent: { ...fixtureGap().spot_equivalent!, zone_low: null },
    })
    expect(cmeBands([none, half], { ...opts, approximate: true })).toEqual([])
  })

  it('sorts by start', () => {
    const bands = cmeBands(
      [
        fixtureGap({ id: 1, formed_at: '2026-12-15T00:00:00Z' }),
        fixtureGap({ id: 2, formed_at: '2026-12-10T00:00:00Z' }),
      ],
      opts,
    )
    expect(bands.map((b) => b.gapId)).toEqual([2, 1])
  })
})

describe('fvgBands', () => {
  it('starts at the middle candle and keeps only open and partial', () => {
    const bands = fvgBands(
      [
        fixtureGap({
          id: 1,
          kind: 'fvg',
          tier: 'minor',
          tf: '1h',
          formed_at: '2026-12-14T12:00:00Z',
        }),
        fixtureGap({ id: 2, kind: 'fvg', tier: 'minor', tf: '1h', status: 'filled', fill_pct: 1 }),
        fixtureGap({
          id: 3,
          kind: 'fvg',
          tier: 'minor',
          tf: '1h',
          status: 'partial',
          fill_pct: 0.4,
        }),
      ],
      { tf: '1h', decimals: 2 },
    )
    expect(bands.map((b) => b.gapId)).toEqual([1, 3].sort((a, b) => a - b))
    const first = bands.find((b) => b.gapId === 1)!
    expect(first.from).toBe(t('2026-12-14T10:00:00Z'))
    expect(first).toMatchObject({ to: null, id: 'fvg:1', label: 'Fair value gap ↑' })
  })
})

describe('nearestOpen, summaries and hover lines', () => {
  const bands = cmeBands(
    [
      fixtureGap({ id: 1, fill_target: 96_150 }),
      fixtureGap({
        id: 2,
        fill_target: 100_000,
        zone_low: 100_000,
        zone_high: 101_000,
        spot_equivalent: {
          ...fixtureGap().spot_equivalent!,
          fill_target: 99_830,
          zone_low: 99_830,
          zone_high: 100_830,
        },
      }),
      fixtureGap({
        id: 3,
        fill_target: 98_000,
        status: 'filled',
        fill_pct: 1,
        filled_at: '2026-12-16T10:30:00Z',
      }),
    ],
    { tf: '1h', approximate: false, decimals: 2 },
  )

  it('ignores filled bands', () => {
    expect(nearestOpen(bands, 99_000)?.gapId).toBe(2)
    expect(nearestOpen(bands, 97_000)?.gapId).toBe(1)
    expect(
      nearestOpen(
        bands.filter((b) => b.style === 'filled'),
        98_000,
      ),
    ).toBeNull()
    expect(nearestOpen([], 1)).toBeNull()
  })

  it('describes a band for the hover card', () => {
    const gap = fixtureGap({ id: 1 })
    const [first] = bands
    const lines = describeBand(first!, gap, 97_350, 2)
    expect(lines[0]).toMatch(/session gap up of/)
    expect(lines).toContain('Fill target 96,150.00')
    expect(lines).toContain('≈ spot 95,980.40 (approximate)')
    expect(lines.at(-2)).toMatch(/^0% filled · −1\.2\d% from price$/)
    expect(lines.at(-1)).toBe('Click for details')
  })

  it('summarises the CME gaps', () => {
    const text = gapSummary(bands, nearestOpen(bands, 97_350), 97_350, 2, 'BTC@cme-continuous')
    expect(text).toBe(
      'CME gaps on BTC: 2 open, nearest 96,150.00, 1.23% below the last price. 1 filled gaps shown faded.',
    )
    expect(gapSummary([], null, null, 2, 'BTC@cme-continuous')).toBeNull()
  })

  it('summarises FVGs', () => {
    const fvgs = fvgBands([fixtureGap({ kind: 'fvg', tier: 'minor', tf: '1h' })], {
      tf: '1h',
      decimals: 2,
    })
    expect(fvgSummary(fvgs, '1h')).toBe('Fair value gaps on 1h: 1 open, drawn when zoomed in.')
    expect(fvgSummary([], '1h')).toBeNull()
  })
})

void (0 as unknown as UTCTimestamp)
