/** The long texts are a file of their own: asked for when the browser is idle, or at a first hint. */
import { useEffect, useState } from 'react'

import type { TermKey } from '@/features/help/terms'
import type { TermText } from '@/features/help/termTexts'

type Texts = Record<TermKey, TermText>

let loaded: Texts | undefined
let pending: Promise<Texts> | undefined

export function loadTermTexts(): Promise<Texts> {
  pending ??= import('@/features/help/termTexts').then(
    (module) => (loaded = module.TERM_TEXTS),
    (error: unknown) => {
      // A failed request is not kept: the next hint asks again.
      pending = undefined
      throw error
    },
  )
  return pending
}

/** Once the first paint is through and the browser has nothing to do. Returns the cancel. */
export function preloadTermTexts(): () => void {
  const load = () => void loadTermTexts().catch(() => {})
  if (typeof window.requestIdleCallback === 'function') {
    const id = window.requestIdleCallback(load)
    return () => window.cancelIdleCallback(id)
  }
  const id = window.setTimeout(load, 2000)
  return () => window.clearTimeout(id)
}

/** The text of a term once `wanted` and loaded; `failed` when it could not be fetched. */
export function useTermText(key: TermKey, wanted: boolean) {
  const [failed, setFailed] = useState(false)
  const [, setTick] = useState(0)
  useEffect(() => {
    if (!wanted || loaded) return
    let live = true
    loadTermTexts().then(
      () => live && setTick((n) => n + 1),
      () => live && setFailed(true),
    )
    return () => {
      live = false
    }
  }, [wanted])
  return { text: loaded?.[key], failed }
}
