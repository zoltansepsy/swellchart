import {
  CandlestickSeries,
  ColorType,
  createChart,
  type CandlestickData,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from 'lightweight-charts'
import { useEffect, useRef } from 'react'

import { useUi } from '@/stores/ui'

/**
 * Reads a design token as an rgba() string. The chart draws on a canvas and needs concrete
 * colours, while the tokens are oklch() custom properties; painting one pixel converts them.
 */
function tokenColor(name: string, alpha = 1): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim()
  const ctx = document.createElement('canvas').getContext('2d', { willReadFrequently: true })
  if (!ctx || !value) return 'rgba(128, 128, 128, 1)'
  ctx.fillStyle = value
  ctx.fillRect(0, 0, 1, 1)
  const [r = 0, g = 0, b = 0, a = 255] = ctx.getImageData(0, 0, 1, 1).data
  return `rgba(${r}, ${g}, ${b}, ${((a / 255) * alpha).toFixed(3)})`
}

function chartTheme() {
  return {
    layout: {
      background: {
        type: ColorType.Solid,
        color: tokenColor('chart-background'),
      },
      textColor: tokenColor('chart-text'),
      fontFamily: getComputedStyle(document.documentElement).getPropertyValue('--font-mono'),
      fontSize: 12,
      // Required by the Lightweight Charts licence (spec: Chart design).
      attributionLogo: true,
    },
    grid: {
      vertLines: { color: tokenColor('chart-grid') },
      horzLines: { color: tokenColor('chart-grid') },
    },
    rightPriceScale: { borderColor: tokenColor('border') },
    timeScale: { borderColor: tokenColor('border') },
  }
}

function candleColors() {
  const up = tokenColor('bull')
  const down = tokenColor('bear')
  return {
    upColor: up,
    downColor: down,
    wickUpColor: up,
    wickDownColor: down,
    borderVisible: false,
  }
}

interface PriceChartProps {
  candles: CandlestickData<UTCTimestamp>[]
  label: string
}

export function PriceChart({ candles, label }: PriceChartProps) {
  const container = useRef<HTMLDivElement>(null)
  const chart = useRef<IChartApi | null>(null)
  const series = useRef<ISeriesApi<'Candlestick'> | null>(null)
  const theme = useUi((s) => s.theme)
  const palette = useUi((s) => s.palette)

  useEffect(() => {
    if (!container.current) return
    const api = createChart(container.current, {
      autoSize: true,
      ...chartTheme(),
    })
    chart.current = api
    series.current = api.addSeries(CandlestickSeries, candleColors())
    return () => {
      api.remove()
      chart.current = null
      series.current = null
    }
  }, [])

  // Re-read the tokens when the theme or palette changes.
  useEffect(() => {
    chart.current?.applyOptions(chartTheme())
    series.current?.applyOptions(candleColors())
  }, [theme, palette])

  useEffect(() => {
    series.current?.setData(candles)
  }, [candles])

  return <div ref={container} role="img" aria-label={label} className="size-full" />
}
