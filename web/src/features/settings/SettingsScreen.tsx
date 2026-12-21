import { Settings } from 'lucide-react'

import { EmptyState } from '@/components/EmptyState'
import { Button } from '@/components/ui/button'
import { useMe } from '@/features/auth/me'
import { supabase } from '@/lib/supabase'
import { useUi } from '@/stores/ui'

export function SettingsScreen() {
  const { theme, palette, setTheme, setPalette } = useUi()
  const me = useMe()

  return (
    <div className="mx-auto flex max-w-2xl flex-col gap-6 p-6">
      {me.data && (
        <section className="flex flex-col gap-1">
          <h2 className="text-base font-medium">Account</h2>
          <p className="text-sm text-muted-foreground">
            {me.data.display_name ?? me.data.email} ·{' '}
            {me.data.role === 'admin' ? 'Admin' : 'Trader'}
          </p>
        </section>
      )}
      <section className="flex flex-col gap-3">
        <h2 className="text-base font-medium">Appearance</h2>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            aria-pressed={theme === 'dark'}
            onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
          >
            Theme: {theme === 'dark' ? 'Dark' : 'Light'}
          </Button>
          <Button
            variant="outline"
            aria-pressed={palette === 'colorblind'}
            onClick={() => setPalette(palette === 'colorblind' ? 'standard' : 'colorblind')}
          >
            Colour-blind palette: {palette === 'colorblind' ? 'On' : 'Off'}
          </Button>
        </div>
      </section>
      <EmptyState icon={Settings} title="Your settings">
        The API already serves your own risk, alert and display settings, and the analysis settings
        everyone shares (an admin changes those). Their forms are built once the screen's mockup is
        approved.
      </EmptyState>
      <Button variant="ghost" className="self-start" onClick={() => void supabase.auth.signOut()}>
        Sign out
      </Button>
    </div>
  )
}
