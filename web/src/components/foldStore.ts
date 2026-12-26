import { create } from 'zustand'

/** What a person opened or closed, until the app is reloaded: by the fold's id. */
export const useFolds = create<Record<string, boolean>>(() => ({}))
