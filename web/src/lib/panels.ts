/**
 * The widths of the panels that slide over a screen's right edge, and the classes that go with them.
 * `rem` is what the chart draws itself narrower by; the classes are written out for Tailwind.
 */
export const PANEL = {
  /** The inspector (desktop) and the side panel (tablet). */
  side: { rem: 20, width: 'w-80', banner: 'right-[20.5rem]' },
  copilotTablet: { rem: 24, width: 'w-96', banner: 'right-[24.5rem]' },
  copilotDesktop: { rem: 28, width: 'w-112', banner: 'right-[28.5rem]', room: 'pr-112' },
} as const
