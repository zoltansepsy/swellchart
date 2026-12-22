import preview from '../../../.storybook/preview'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { userDefaults, userSettings } from '@/test/settingsFixtures'
import { RISK_PAGE } from './personalFields'
import { SettingsForm } from './form/SettingsForm'

const meta = preview.meta({
  title: 'Settings/Form',
  component: SettingsForm,
  tags: ['autodocs'],
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

/** An unsaved risk above the cap, and a server error on another field: the save bar and both errors. */
export const WithErrors = meta.story({
  render: () => (
    <Providers path="/settings/risk">
      <div className="mx-auto max-w-2xl p-4">
        <SettingsForm
          pages={[RISK_PAGE]}
          label="Risk and sizing"
          values={userSettings}
          defaults={userDefaults}
          onSave={() => Promise.resolve()}
          initial={{
            draft: { 'risk.risk_per_trade': '3', 'risk.margin_budget_per_trade': '150' },
            serverErrors: { 'risk.margin_budget_per_trade': 'At most 100%' },
          }}
        />
      </div>
    </Providers>
  ),
})
