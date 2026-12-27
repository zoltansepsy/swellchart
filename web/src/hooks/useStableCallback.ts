import { useCallback, useLayoutEffect, useRef } from 'react'

/**
 * One function for the life of the component that always does what the newest one would, so that a
 * memoised child does not draw again for it. For event handlers only: not for use while drawing.
 */
export function useStableCallback<A extends unknown[]>(fn: (...args: A) => void) {
  const latest = useRef(fn)
  useLayoutEffect(() => {
    latest.current = fn
  })
  return useCallback((...args: A) => latest.current(...args), [])
}
