import { useEffect, useState } from 'react'

import type { Tone } from '@/features/chart/overlays/types'

/** Mirrors `--font-mono`: the canvas needs a literal family, and re-measures once it loads. */
export const CHART_FONT = "'JetBrains Mono Variable', ui-monospace, monospace"

type Rgba = readonly [number, number, number, number]

let canvas: HTMLCanvasElement | null = null

/** A design token as [r, g, b, a]. The tokens are oklch() and the chart paints on a canvas, so one
 * pixel is painted to convert (reusing one canvas). */
function readToken(name: string): Rgba {
  const value = getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim()
  canvas ??= document.createElement('canvas')
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  if (!ctx || !value) return [128, 128, 128, 1]
  ctx.clearRect(0, 0, 1, 1)
  ctx.fillStyle = value
  ctx.fillRect(0, 0, 1, 1)
  const [r = 0, g = 0, b = 0, a = 255] = ctx.getImageData(0, 0, 1, 1).data
  return [r, g, b, a / 255]
}

function css([r, g, b, a]: Rgba, alpha = 1): string {
  return `rgba(${r}, ${g}, ${b}, ${(a * alpha).toFixed(3)})`
}

/** One token as an rgba() string. */
export function tokenColor(name: string, alpha = 1): string {
  return css(readToken(name), alpha)
}

export interface ChartColors {
  background: string
  text: string
  grid: string
  border: string
  crosshair: string
  crosshairLabel: string
  bull: string
  bear: string
  bullFill: string
  bearFill: string
  warning: string
  indicator: string
  indicatorSignal: string
  /** Dashed guide lines such as RSI 70 and 30. */
  guide: string
  accent: string
  /** Any token tone, with an optional alpha. Overlays take their colours only from here. */
  tone(tone: Tone, alpha?: number): string
}

const TONE_TOKENS: Record<Tone, string> = {
  invalidation: 'invalidation',
  target: 'target',
  'gap-cme': 'gap-cme',
  'gap-fvg': 'gap-fvg',
  accent: 'primary',
  warning: 'warning',
  bull: 'bull',
  bear: 'bear',
  muted: 'chart-text',
  'scenario-1': 'scenario-1',
  'scenario-2': 'scenario-2',
  'scenario-3': 'scenario-3',
  'scenario-4': 'scenario-4',
  'scenario-5': 'scenario-5',
}

export function readChartColors(): ChartColors {
  const tones = Object.fromEntries(
    (Object.keys(TONE_TOKENS) as Tone[]).map((t) => [t, readToken(TONE_TOKENS[t])]),
  ) as Record<Tone, Rgba>
  const text = readToken('chart-text')
  return {
    background: tokenColor('chart-background'),
    text: css(text),
    grid: tokenColor('chart-grid'),
    border: tokenColor('border'),
    crosshair: css(text, 0.6),
    crosshairLabel: tokenColor('popover'),
    bull: css(tones.bull),
    bear: css(tones.bear),
    bullFill: css(tones.bull, 0.5),
    bearFill: css(tones.bear, 0.5),
    warning: css(tones.warning),
    indicator: tokenColor('indicator'),
    indicatorSignal: tokenColor('indicator-signal'),
    guide: css(text, 0.5),
    accent: css(tones.accent),
    tone: (t, alpha = 1) => css(tones[t], alpha),
  }
}

/**
 * A counter that grows whenever the theme or palette changes (a class or data-palette change on
 * <html>), so the chart re-reads its colours. It follows <html> itself, not the store, so it also
 * works in Storybook, where a toolbar sets the theme.
 */
export function useTokenVersion(): number {
  const [version, setVersion] = useState(0)
  useEffect(() => {
    const root = document.documentElement
    const observer = new MutationObserver(() => setVersion((v) => v + 1))
    observer.observe(root, { attributes: true, attributeFilter: ['class', 'data-palette'] })
    return () => observer.disconnect()
  }, [])
  return version
}
