import { create } from 'zustand'

export type ReplaySpeed = 1 | 2 | 4 | 8

interface ReplayState {
  /** The instrument being replayed; null when not replaying. */
  instrument: string | null
  /** The replay time (unix seconds, a bar close); null until the domain has loaded. */
  time: number | null
  /** The clock when replay started: frozen, so the domain does not drift. */
  now: number | null
  playing: boolean
  speed: ReplaySpeed
  start: (instrument: string, now: number) => void
  setTime: (time: number) => void
  setPlaying: (playing: boolean) => void
  setSpeed: (speed: ReplaySpeed) => void
  exit: () => void
}

/** Replay state. Not persisted: a reload always shows the live chart. */
export const useReplay = create<ReplayState>()((set) => ({
  instrument: null,
  time: null,
  now: null,
  playing: false,
  speed: 1,
  start: (instrument, now) => set({ instrument, now, time: null, playing: false }),
  setTime: (time) => set({ time }),
  setPlaying: (playing) => set({ playing }),
  setSpeed: (speed) => set({ speed }),
  exit: () => set({ instrument: null, time: null, now: null, playing: false }),
}))

/** Replay is active only for the instrument it started on, so switching instrument ends it. */
export const replayActiveFor = (key: string | null) => (s: ReplayState) =>
  s.instrument !== null && s.instrument === key
