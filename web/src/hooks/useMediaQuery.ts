import { useSyncExternalStore } from 'react'

const lists = new Map<string, MediaQueryList>()

function listFor(query: string): MediaQueryList {
  let list = lists.get(query)
  if (!list) {
    list = window.matchMedia(query)
    lists.set(query, list)
  }
  return list
}

/** Whether a CSS media query matches, kept current as the window changes. */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (notify) => {
      const list = listFor(query)
      list.addEventListener('change', notify)
      return () => list.removeEventListener('change', notify)
    },
    () => listFor(query).matches,
    () => false,
  )
}
