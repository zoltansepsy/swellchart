// @vitest-environment node
/// <reference types="node" />
import { existsSync, readFileSync } from 'node:fs'

import { describe, expect, it } from 'vitest'

import { THEME_COLORS } from '@/pwa/themeColor'
import { oklchToLinearRgb, readTokens } from '@/test/oklch'

const publicUrl = (path: string) => new URL(`../../public/${path}`, import.meta.url)
const manifest = JSON.parse(readFileSync(publicUrl('manifest.webmanifest'), 'utf8')) as {
  start_url: string
  display: string
  scope: string
  theme_color: string
  background_color: string
  icons: { src: string; sizes: string; purpose?: string }[]
}
const indexHtml = readFileSync(new URL('../../index.html', import.meta.url), 'utf8')

const hexToRgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
const encode = (c: number) => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055)

describe('manifest', () => {
  it('opens the chart as a standalone app', () => {
    expect(manifest.start_url).toBe('/chart')
    expect(manifest.scope).toBe('/')
    expect(manifest.display).toBe('standalone')
  })

  it('has 192, 512 and maskable icons that exist', () => {
    const sizes = manifest.icons.map((i) => i.sizes)
    expect(sizes).toEqual(expect.arrayContaining(['192x192', '512x512']))
    expect(manifest.icons.some((i) => i.purpose === 'maskable')).toBe(true)
    for (const icon of manifest.icons) {
      expect(existsSync(publicUrl(icon.src.slice(1))), icon.src).toBe(true)
    }
    expect(existsSync(publicUrl('icons/apple-touch-icon.png'))).toBe(true)
  })

  it('uses the dark background colour everywhere', () => {
    expect(manifest.theme_color).toBe(THEME_COLORS.dark)
    expect(manifest.background_color).toBe(THEME_COLORS.dark)
    expect(indexHtml).toContain(`<meta name="theme-color" content="${THEME_COLORS.dark}" />`)
  })
})

describe('THEME_COLORS', () => {
  const tokens = readTokens()
  const light = tokens.get(':root')!
  const dark = { ...light, ...tokens.get('.dark') }

  it.each([
    ['dark', dark],
    ['light', light],
  ] as const)('%s matches the --background token', (theme, vars) => {
    const expected = oklchToLinearRgb(vars.background!).map((c) => Math.round(encode(c) * 255))
    const actual = hexToRgb(THEME_COLORS[theme])
    actual.forEach((channel, i) => expect(Math.abs(channel - expected[i]!)).toBeLessThanOrEqual(1))
  })
})
