// @vitest-environment node
/// <reference types="node" />
import { readFileSync } from 'node:fs'

import { describe, expect, it } from 'vitest'

// Read from disk: Vitest does not process CSS, so a ?raw import comes back empty.
const css = readFileSync(new URL('./tokens.css', import.meta.url), 'utf8')

/**
 * Spec (Visual language): all text meets WCAG 2.1 AA contrast in both themes. Every colour token
 * that can be used as text must reach 4.5:1 on every surface, in both themes and both palettes.
 */

type Rgb = [number, number, number]

function blocks(source: string): Map<string, Record<string, string>> {
  const out = new Map<string, Record<string, string>>()
  if (!source.includes('--background')) throw new Error('tokens.css did not load')
  const withoutComments = source.replace(/\/\*[\s\S]*?\*\//g, '')
  for (const [, selector, body] of withoutComments.matchAll(/([^{}]+)\{([^}]*)\}/g)) {
    const vars: Record<string, string> = {}
    for (const [, name, value] of body!.matchAll(/--([\w-]+):\s*([^;]+);/g)) vars[name!] = value!
    out.set(selector!.trim().replaceAll("'", '"'), vars)
  }
  return out
}

/** oklch() to linear sRGB, clipped to the gamut. */
function toLinearRgb(value: string): Rgb {
  const match = /oklch\(([\d.]+) ([\d.]+) ([\d.]+)/.exec(value)
  if (!match) throw new Error(`Not an oklch() colour: ${value}`)
  const [L, C, H] = [Number(match[1]), Number(match[2]), Number(match[3])]
  const a = C * Math.cos((H * Math.PI) / 180)
  const b = C * Math.sin((H * Math.PI) / 180)
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
  const s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3
  const clip = (x: number) => Math.min(1, Math.max(0, x))
  return [
    clip(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
    clip(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
    clip(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s),
  ]
}

function contrast(fg: string, bg: string): number {
  const lum = ([r, g, b]: Rgb) => 0.2126 * r + 0.7152 * g + 0.0722 * b
  const [x, y] = [lum(toLinearRgb(fg)), lum(toLinearRgb(bg))]
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)
}

const tokens = blocks(css)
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

  it('primary-foreground reads at AA on primary', () => {
    expect(contrast(theme['primary-foreground']!, theme.primary!)).toBeGreaterThanOrEqual(4.5)
  })
})
