import { useCopilot } from '@/stores/copilot'
import { useJournalDrafts } from '@/stores/journalDrafts'
import { useLive } from '@/stores/live'
import { useMatchReview } from '@/stores/matchReview'
import { useRoadMapDraft } from '@/stores/roadMapDraft'
import { useUi } from '@/stores/ui'

/** UI state that came from one user's data; dropped when another user signs in. */
export function resetUserScopedState() {
  useLive.getState().reset()
  useCopilot.getState().reset()
  useMatchReview.getState().close()
  useJournalDrafts.getState().reset()
  useRoadMapDraft.getState().close()
  useUi.getState().clearSelection()
  useUi.setState({
    scenarioOrder: [],
    scenarioImplicit: null,
    copilotOpen: false,
    underCopilot: null,
    paletteOpen: false,
    roadMapFit: null,
  })
}
