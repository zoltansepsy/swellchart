import { Button } from '@/components/ui/button'
import { useUi } from '@/stores/ui'

/** Show or hide the gaps and the FVGs on the chart (shortcuts G and F). */
export function OverlayToggles() {
  const showGaps = useUi((s) => s.showGaps)
  const showFvgs = useUi((s) => s.showFvgs)
  const toggleGaps = useUi((s) => s.toggleGaps)
  const toggleFvgs = useUi((s) => s.toggleFvgs)
  return (
    <div role="group" aria-label="Chart overlays" className="flex flex-col gap-1">
      {(
        [
          ['Gaps', 'g', showGaps, toggleGaps],
          ['FVGs', 'f', showFvgs, toggleFvgs],
        ] as const
      ).map(([label, key, pressed, toggle]) => (
        <Button
          key={label}
          size="sm"
          variant={pressed ? 'secondary' : 'ghost'}
          aria-pressed={pressed}
          aria-keyshortcuts={key.toUpperCase()}
          className="justify-between"
          onClick={toggle}
        >
          {label}
          <kbd aria-hidden className="price text-xs text-muted-foreground">
            {key.toUpperCase()}
          </kbd>
        </Button>
      ))}
    </div>
  )
}
