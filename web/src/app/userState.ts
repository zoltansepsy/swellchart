import { useLive } from '@/stores/live'
import { useUi } from '@/stores/ui'

/** UI state that came from one user's data; dropped when another user signs in. */
export function resetUserScopedState() {
  useLive.getState().reset()
  useUi.getState().clearSelection()
  useUi.setState({
    scenarioOrder: [],
    scenarioImplicit: null,
    copilotOpen: false,
    copilotTopic: null,
    paletteOpen: false,
  })
}
