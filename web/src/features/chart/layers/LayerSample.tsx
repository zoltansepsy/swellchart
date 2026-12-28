import type { ReactNode } from 'react'

import type { TermKey } from '@/features/help/terms'

const AREA = 'h-full w-full border'

/** Looks like the thing on the chart, in a 28 x 16 px box; nothing for a term with no mark. */
export function LayerSample({ term }: { term: TermKey }) {
  return (
    <span aria-hidden className="flex h-4 w-7 flex-col justify-center">
      {SAMPLES[term]}
    </span>
  )
}

const SAMPLES: Partial<Record<TermKey, ReactNode>> = {
  'cme-gap': <span className={`${AREA} border-gap-cme bg-gap-cme/30`} />,
  'fair-value-gap': <span className={`${AREA} border-gap-fvg bg-gap-fvg/30`} />,
  'wave-count': <span className="border-t-2 border-scenario-1" />,
  // The entry is solid and the liquidation dotted, as on the chart.
  'your-position': (
    <span className="flex h-full flex-col justify-between py-0.5">
      <span className="border-t-2 border-bull" />
      <span className="border-t-2 border-dotted border-invalidation" />
    </span>
  ),
  // A stage up, a stage down and the path between them.
  'road-map': (
    <svg viewBox="0 0 28 16" className="h-4 w-7">
      <rect x="2" y="2" width="11" height="6" className="fill-bull/35" />
      <rect x="15" y="9" width="11" height="6" className="fill-bear/35" />
      <path
        d="M1 12 L8 4 L20 12 L27 8"
        className="fill-none stroke-primary"
        strokeDasharray="3 2"
      />
    </svg>
  ),
  'trend-filter': <span className="h-1 self-stretch rounded-xs bg-primary" />,
  release: <span className="h-full self-center border-l-2 border-dotted border-muted-foreground" />,
  'news-mark': (
    <span className="size-4 self-center rounded-full border-2 border-muted-foreground" />
  ),
  // A mark's name on its plate, with the thin line to its candle.
  'sudden-move': (
    <svg viewBox="0 0 28 16" className="h-4 w-7">
      <rect
        x="1"
        y="1"
        width="18"
        height="10"
        rx="2"
        className="fill-none stroke-muted-foreground"
      />
      <path
        d="M10 3 V8 M7 6 L10 9 L13 6 M19 10 L26 15"
        className="fill-none stroke-muted-foreground"
      />
    </svg>
  ),
  // Turning points joined by a thin line.
  swing: (
    <svg viewBox="0 0 28 16" className="h-4 w-7">
      <path d="M3 13 L11 4 L19 11 L26 3" className="fill-none stroke-muted-foreground" />
      {[
        [3, 13],
        [11, 4],
        [19, 11],
        [26, 3],
      ].map(([x, y]) => (
        <circle key={x} cx={x} cy={y} r="2" className="fill-muted-foreground" />
      ))}
    </svg>
  ),
}
