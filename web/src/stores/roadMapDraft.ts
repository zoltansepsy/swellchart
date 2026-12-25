import { create } from 'zustand'

import type { FormDraft, Problems } from '@/features/roadmap/draft'

/** The open road map form. */
export interface OpenForm {
  /** The road map edited; null for a new one. */
  id: number | null
  /** The revision the edit started from. */
  revision: number
  /** One per opened form; for a new road map also its create key, so saving twice stores one. */
  key: string
  draft: FormDraft
  /** As opened or last saved: a draft that differs has changes to lose. */
  base: FormDraft
  /** Shown once a save was refused. */
  problems: Problems
  /**
   * Said once a new road map turned out to be stored already: the instrument it is stored for,
   * where the form had another, or that it could not be read.
   */
  notice?: { instrument: string } | 'unread'
}

interface RoadMapDraftState {
  form: OpenForm | null
  open: (form: Omit<OpenForm, 'base'>) => void
  /** Does nothing when no form is open. */
  change: (change: Partial<OpenForm>) => void
  close: () => void
}

/**
 * The half-written road map. In memory only: it outlives the screen, which a turned phone replaces
 * with the chart, but not the page or the member (`resetUserScopedState`).
 */
export const useRoadMapDraft = create<RoadMapDraftState>()((set) => ({
  form: null,
  open: (form) => set({ form: { ...form, base: form.draft } }),
  change: (change) => set((s) => (s.form ? { form: { ...s.form, ...change } } : s)),
  close: () => set({ form: null }),
}))
