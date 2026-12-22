import type { ReactNode } from 'react'

import { QueryStates } from '@/components/QueryStates'
import type { FormPage } from './form/fields'
import { SettingsForm } from './form/SettingsForm'
import { combineQueries, useSaveUserSettings, useUserDefaults, useUserSettings } from './queries'
import { SettingsSkeleton } from './SettingsSkeleton'

interface PersonalSettingsSectionProps {
  page: FormPage
  /** Notices above the form. */
  before?: (values: object) => ReactNode
  /** Extra content under the form. */
  after?: ReactNode
}

/** One page of the signed-in user's own settings (risk, filters, fees, alerts, display). */
export function PersonalSettingsSection({ page, before, after }: PersonalSettingsSectionProps) {
  const query = combineQueries(useUserSettings(), useUserDefaults())
  const save = useSaveUserSettings()
  return (
    <QueryStates query={query} label="settings" skeleton={<SettingsSkeleton />}>
      {([values, defaults]) => (
        <div className="flex flex-col gap-4">
          <SettingsForm
            pages={[page]}
            label={page.label}
            values={values}
            defaults={defaults}
            before={before?.(values)}
            onSave={(change) => save.mutateAsync(change)}
          />
          {after}
        </div>
      )}
    </QueryStates>
  )
}
