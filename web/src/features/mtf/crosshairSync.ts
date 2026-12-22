import { createContext } from 'react'

export interface CursorMessage {
  /** Who moved it (a cell's timeframe). */
  source: string
  time: number | null
  price: number | null
}

export interface CrosshairHub {
  publish(message: CursorMessage): void
  /** Every message, the sender's own included: filtering is the link's job. */
  subscribe(listener: (message: CursorMessage) => void): () => void
}

/** One hub per grid: the charts' crosshair moves go through it. */
export function createCrosshairHub(): CrosshairHub {
  const listeners = new Set<(message: CursorMessage) => void>()
  return {
    publish: (message) => listeners.forEach((l) => l(message)),
    subscribe(listener) {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
  }
}

export const CrosshairHubContext = createContext<CrosshairHub | null>(null)
