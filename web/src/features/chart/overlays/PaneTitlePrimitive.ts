import type { IPanePrimitive, IPrimitivePaneRenderer } from 'lightweight-charts'

import { CHART_FONT } from '@/features/chart/colors'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

/** A text at the top of a pane, left or right ("RSI, 0 to 100"): the example pane primitive. */
export class PaneTitlePrimitive implements IPanePrimitive {
  private readonly view = {
    zOrder: () => 'top' as const,
    renderer: (): IPrimitivePaneRenderer => ({
      draw: (target: DrawTarget) => {
        target.useMediaCoordinateSpace(({ context, mediaSize }) => {
          context.font = `12px ${CHART_FONT}`
          context.fillStyle = this.color
          context.textBaseline = 'top'
          // A narrow chart keeps the name without what follows it.
          const fits = context.measureText(this.text).width <= mediaSize.width / 2
          const shown = fits ? this.text : this.text.split(/[,:]/)[0]!
          const x = this.right ? mediaSize.width - 8 - context.measureText(shown).width : 8
          context.fillText(shown, x, 6)
        })
      },
    }),
  }
  private views = [this.view]
  private requestUpdate: (() => void) | null = null

  private text: string
  private color: string
  private right = false

  constructor(text: string, color: string) {
    this.text = text
    this.color = color
  }

  attached(param: { requestUpdate: () => void }) {
    this.requestUpdate = param.requestUpdate
  }

  detached() {
    this.requestUpdate = null
  }

  paneViews() {
    return this.views
  }

  setText(text: string) {
    if (text === this.text) return
    this.text = text
    this.requestUpdate?.()
  }

  setRight(right: boolean) {
    if (right === this.right) return
    this.right = right
    this.requestUpdate?.()
  }

  applyColors(colors: { text: string }) {
    if (colors.text === this.color) return
    this.color = colors.text
    this.requestUpdate?.()
  }
}
