import { useEffect, useRef } from 'react'

import { effectiveTime, stepTime } from '@/features/mtf/replay/domain'
import { useReplay } from '@/features/mtf/replay/replayStore'

/**
 * Plays replay: one step along the domain every 1000 / speed ms, until the end (then it stops).
 * `prefetch` is told the next time before it is needed. Playback pauses while the tab is hidden.
 */
export function usePlayback(domain: readonly number[], prefetch: (t: number) => void) {
  const playing = useReplay((s) => s.playing)
  const speed = useReplay((s) => s.speed)
  const domainRef = useRef(domain)
  const prefetchRef = useRef(prefetch)
  useEffect(() => {
    domainRef.current = domain
    prefetchRef.current = prefetch
  })

  useEffect(() => {
    if (!playing) return
    const tick = () => {
      const { time, setTime, setPlaying } = useReplay.getState()
      const list = domainRef.current
      if (time === null || list.length === 0) return
      const at = effectiveTime(list, time)
      const next = stepTime(list, at, 1)
      if (next === at) {
        setPlaying(false)
        return
      }
      setTime(next)
      const after = stepTime(list, next, 1)
      if (after !== next) prefetchRef.current(after)
    }
    const timer = setInterval(tick, 1000 / speed)
    const onVisibility = () => {
      if (document.hidden) useReplay.getState().setPlaying(false)
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [playing, speed])
}
