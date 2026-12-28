import { Switch } from '@/components/ui/switch'
import { useUi } from '@/stores/ui'
import { SegmentedInput } from './form/controls/choices'

/** Theme and palette are settings of this device, applied at once. */
export function DisplayDevice() {
  const { theme, palette, setTheme, setPalette } = useUi()
  return (
    <section aria-labelledby="this-device" className="overflow-hidden rounded-lg border bg-card">
      <h3 id="this-device" className="border-b px-4 py-2.5 text-sm font-medium">
        This device
      </h3>
      <div className="divide-y">
        <div className="flex min-h-10 items-center justify-between gap-4 px-4 py-3">
          <span className="flex flex-col">
            <span className="text-sm font-medium">Theme</span>
            <span className="text-xs text-muted-foreground">Dark or light screens.</span>
          </span>
          <SegmentedInput
            label="Theme"
            options={[
              { value: 'dark', label: 'Dark' },
              { value: 'light', label: 'Light' },
            ]}
            value={theme}
            onChange={(next) => setTheme(next === 'light' ? 'light' : 'dark')}
          />
        </div>
        <label className="flex min-h-10 items-center justify-between gap-4 px-4 py-3">
          <span className="flex flex-col">
            <span className="text-sm font-medium">Colour-blind palette</span>
            <span className="text-xs text-muted-foreground">
              Colours for rising and falling that are easier to tell apart.
            </span>
          </span>
          <Switch
            checked={palette === 'colorblind'}
            onCheckedChange={(on) => setPalette(on ? 'colorblind' : 'standard')}
          />
        </label>
      </div>
    </section>
  )
}
