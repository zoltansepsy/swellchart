import { useMediaQuery } from '@/hooks/useMediaQuery'

export type LayoutMode = 'phone' | 'tablet' | 'desktop'

export interface Layout {
  mode: LayoutMode
  /** A phone turned to landscape: the chart fills the screen and every bar is hidden. */
  fullscreenChart: boolean
}

export type LayoutOverride = Layout

/** Tailwind's md and xl breakpoints. */
export const TABLET_QUERY = '(min-width: 768px)'
export const DESKTOP_QUERY = '(min-width: 1280px)'
export const PHONE_LANDSCAPE_QUERY =
  '(orientation: landscape) and (max-height: 500px) and (pointer: coarse)'

/**
 * The one place that decides the layout (spec: Layout). Stories and tests can force it with
 * `override`; Tailwind's responsive classes only tune spacing inside components.
 */
export function useLayout(override?: LayoutOverride): Layout {
  const tablet = useMediaQuery(TABLET_QUERY)
  const desktop = useMediaQuery(DESKTOP_QUERY)
  const landscape = useMediaQuery(PHONE_LANDSCAPE_QUERY)
  if (override) return override
  // A landscape phone is wider than 768 px, so it is checked first.
  if (landscape) return { mode: 'phone', fullscreenChart: true }
  if (desktop) return { mode: 'desktop', fullscreenChart: false }
  if (tablet) return { mode: 'tablet', fullscreenChart: false }
  return { mode: 'phone', fullscreenChart: false }
}
