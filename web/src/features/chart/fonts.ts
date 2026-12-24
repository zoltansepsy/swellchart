/**
 * Calls `listener` when a web font has arrived: text measured or drawn on a canvas before that has
 * the fallback font's width. Returns the way to stop.
 */
export function onFontsLoaded(listener: () => void): () => void {
  const fonts = typeof document === 'undefined' ? undefined : document.fonts
  fonts?.addEventListener('loadingdone', listener)
  return () => fonts?.removeEventListener('loadingdone', listener)
}
