export interface Registry<K, V> {
  set(key: K, value: V): void
  delete(key: K): void
  /** A new Map on every change, so it works as a useSyncExternalStore snapshot. */
  getSnapshot(): ReadonlyMap<K, V>
  subscribe(listener: () => void): () => void
}

export function createRegistry<K, V>(): Registry<K, V> {
  let snapshot: ReadonlyMap<K, V> = new Map()
  const listeners = new Set<() => void>()
  const publish = (next: Map<K, V>) => {
    snapshot = next
    for (const listener of [...listeners]) listener()
  }
  return {
    set(key, value) {
      const next = new Map(snapshot)
      next.set(key, value)
      publish(next)
    },
    delete(key) {
      if (!snapshot.has(key)) return
      const next = new Map(snapshot)
      next.delete(key)
      publish(next)
    },
    getSnapshot: () => snapshot,
    subscribe(listener) {
      listeners.add(listener)
      return () => void listeners.delete(listener)
    },
  }
}
