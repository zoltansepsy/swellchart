import { create } from 'zustand'

/** The hint whose card opened last, so that the others close. */
export const useOpenHint = create<{ id: string | null }>(() => ({ id: null }))
