/** Reads tokens.css and converts oklch() colours. Shared by the token and PWA tests. */
import { readFileSync } from 'node:fs'

export type Rgb = [number, number, number]

// Read from disk: Vitest does not process CSS, so a ?raw import comes back empty.
const tokensUrl = new URL('../styles/tokens.css', import.meta.url)

/** The CSS variables of every block in tokens.css, by selector. */
export function readTokens(): Map<string, Record<string, string>> {
  const source = readFileSync(tokensUrl, 'utf8')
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
export function oklchToLinearRgb(value: string): Rgb {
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

/** oklch() to an sRGB hex string such as #1a1b1e. */
export function oklchToHex(value: string): string {
  const encode = (c: number) => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055)
  return (
    '#' +
    oklchToLinearRgb(value)
      .map((c) =>
        Math.round(encode(c) * 255)
          .toString(16)
          .padStart(2, '0'),
      )
      .join('')
  )
}
