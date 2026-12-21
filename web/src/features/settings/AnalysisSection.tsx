import { QueryStates } from '@/components/QueryStates'
import { ANALYSIS_PAGES } from './analysisFields'
import { SettingsForm } from './form/SettingsForm'
import { Notice } from './Notice'
import {
  combineQueries,
  useAllInstruments,
  useAnalysisDefaults,
  useAnalysisSettings,
  useSaveAnalysisSettings,
} from './queries'
import { SettingsSkeleton } from './SettingsSkeleton'

/** The shared analysis settings (admin). One Save sends the changes of every tab. */
export function AnalysisSection() {
  const query = combineQueries(useAnalysisSettings(), useAnalysisDefaults())
  const instruments = useAllInstruments()
  const save = useSaveAnalysisSettings()
  return (
    <QueryStates query={query} label="analysis settings" skeleton={<SettingsSkeleton />}>
      {([values, defaults]) => (
        <SettingsForm
          pages={ANALYSIS_PAGES}
          label="the analysis settings"
          values={values}
          defaults={defaults}
          context={{ instrumentKeys: instruments.data?.map((i) => i.key) }}
          before={<Notice>These apply to everyone&apos;s analysis.</Notice>}
          onSave={(change) => save.mutateAsync(change)}
        />
      )}
    </QueryStates>
  )
}
