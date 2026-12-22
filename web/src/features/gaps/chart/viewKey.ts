/**
 * What a primitive's views were last computed from. Lightweight Charts calls `updateAllViews`
 * many times per frame (about 18 in a pan with the default panes); computing the same coordinates
 * each time was most of the overlays' cost. Fill `next` with the inputs and call `same()`.
 */
export class ViewKey {
  readonly next: number[] = []
  private last: number[] = []

  /** True when the inputs equal the last ones that were kept. Otherwise remembers them. */
  same(): boolean {
    const n = this.next.length
    if (n === this.last.length) {
      let equal = true
      for (let i = 0; i < n; i++) {
        // NaN never equals itself: an input that could not be read forces a recompute.
        if (this.next[i] !== this.last[i]) {
          equal = false
          break
        }
      }
      if (equal) return true
    }
    this.last = this.next.slice()
    return false
  }

  /** Forgets the inputs: the next `same()` is false. */
  reset(): void {
    this.last = []
  }
}
