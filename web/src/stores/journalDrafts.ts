import { create } from 'zustand'

import type { JournalMode } from '@/features/plans/format'
import type { PlanStatus } from '@/lib/plans'

/** A journal entry being written, and what became of the last try to save it. */
export interface JournalDraft {
  mode: JournalMode
  /** The plan's status when the form opened, to say what changed since. */
  status: PlanStatus
  price: string
  notes: string
  /** The text whose far-from-the-entry price was asked about; editing it asks again. */
  asked: string | null
  /** The card that last sent or asked, so that only it announces the answer; null once it is gone. */
  by: string | null
  /** The key of the entry last sent, with what it said. */
  sent: { content: string; key: string } | null
  sending: boolean
  /** Why the last try failed. */
  error: Error | null
}

interface JournalDrafts {
  /** By plan id. */
  drafts: Readonly<Record<number, JournalDraft>>
  /** Starts an empty entry, in place of the plan's current one. */
  start: (planId: number, mode: JournalMode, status: PlanStatus) => void
  /** Does nothing when the plan has no draft. */
  edit: (planId: number, change: Partial<JournalDraft>) => void
  drop: (planId: number) => void
  /** The answer to the request sent under `key`; one for another entry is ignored. */
  settle: (planId: number, key: string, error?: Error) => void
  reset: () => void
}

function without(drafts: JournalDrafts['drafts'], planId: number) {
  const rest = { ...drafts }
  delete rest[planId]
  return rest
}

/**
 * Half-written journal entries. In memory only: they outlive the plan card, which a turned phone or
 * a resized window unmounts, but not the page or the member (`resetUserScopedState`).
 */
export const useJournalDrafts = create<JournalDrafts>()((set) => ({
  drafts: {},
  start: (planId, mode, status) =>
    set((s) => ({
      drafts: {
        ...s.drafts,
        [planId]: {
          mode,
          status,
          price: '',
          notes: '',
          asked: null,
          by: null,
          sent: null,
          sending: false,
          error: null,
        },
      },
    })),
  edit: (planId, change) =>
    set((s) => {
      const draft = s.drafts[planId]
      return draft ? { drafts: { ...s.drafts, [planId]: { ...draft, ...change } } } : s
    }),
  drop: (planId) => set((s) => ({ drafts: without(s.drafts, planId) })),
  settle: (planId, key, error) =>
    set((s) => {
      const draft = s.drafts[planId]
      if (draft?.sent?.key !== key) return s
      return {
        drafts: error
          ? { ...s.drafts, [planId]: { ...draft, sending: false, error } }
          : without(s.drafts, planId),
      }
    }),
  reset: () => set({ drafts: {} }),
}))
