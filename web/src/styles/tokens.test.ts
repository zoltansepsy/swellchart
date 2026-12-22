// @vitest-environment node
/// <reference types="node" />
import { describe, expect, it } from 'vitest'

import { oklchToLinearRgb, readTokens, type Rgb } from '@/test/oklch'

/**
 * Spec (Visual language): all text meets WCAG 2.1 AA contrast in both themes. Every colour token
 * that can be used as text must reach 4.5:1 on every surface, in both themes and both palettes.
 */

function contrast(fg: string, bg: string): number {
  const lum = ([r, g, b]: Rgb) => 0.2126 * r + 0.7152 * g + 0.0722 * b
  const [x, y] = [lum(oklchToLinearRgb(fg)), lum(oklchToLinearRgb(bg))]
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)
}

const tokens = readTokens()
const light = tokens.get(':root')!
const dark = { ...light, ...tokens.get('.dark') }
const themes = {
  light,
  dark,
  'light colour-blind': {
    ...light,
    ...tokens.get(':root[data-palette="colorblind"]'),
  },
  'dark colour-blind': {
    ...dark,
    ...tokens.get(':root[data-palette="colorblind"]'),
    ...tokens.get('.dark[data-palette="colorblind"]'),
  },
}

const TEXT_TOKENS = [
  'foreground',
  'muted-foreground',
  'primary',
  'destructive',
  'bull',
  'bear',
  'invalidation',
  'target',
  'gap-cme',
  'gap-fvg',
  'warning',
  'scenario-1',
  'scenario-2',
  'scenario-3',
  'scenario-4',
  'scenario-5',
]
/** Lines drawn on the chart need 3:1 (WCAG non-text contrast) against its background. */
const CHART_LINE_TOKENS = ['indicator', 'indicator-signal']
const SURFACES = ['background', 'card', 'popover']

describe.each(Object.entries(themes))('%s theme', (_name, theme) => {
  it.each(TEXT_TOKENS)('%s reads at AA on every surface', (token) => {
    for (const surface of SURFACES) {
      expect(
        contrast(theme[token]!, theme[surface]!),
        `${token} on ${surface}`,
      ).toBeGreaterThanOrEqual(4.5)
    }
  })

  it.each(CHART_LINE_TOKENS)('%s reaches 3:1 on the chart background', (token) => {
    expect(contrast(theme[token]!, theme['chart-background']!)).toBeGreaterThanOrEqual(3)
  })

  it('primary-foreground reads at AA on primary', () => {
    expect(contrast(theme['primary-foreground']!, theme.primary!)).toBeGreaterThanOrEqual(4.5)
  })
})
