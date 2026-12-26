/*
 * Runs in the page before the app's own scripts (`page.addInitScript`), so it has to be one
 * self-contained function. It notes every text a canvas draws, with its box in canvas pixels, and
 * forgets them when the canvas is cleared, so `window.__canvas` always holds what is on screen.
 */

export interface CanvasText {
  text: string
  /** Left, top, right, bottom of the glyphs, in canvas pixels. */
  box: [number, number, number, number]
  /** Font size in canvas pixels. */
  size: number
  /** Drawn inside a wave pill: the main count's wave number. */
  wave: boolean
}

declare global {
  interface Window {
    __canvas: Map<HTMLCanvasElement, CanvasText[]>
    /** Rises with every DOM change and canvas text: the page is quiet when it stops rising. */
    __changes: number
  }
}

export function record(): void {
  type Box = [number, number, number, number]
  // The height of a wave pill (`WavePrimitive`), whose ends are half circles.
  const PILL = 18
  const context = CanvasRenderingContext2D.prototype
  const texts = new Map<HTMLCanvasElement, CanvasText[]>()
  const pills = new WeakMap<CanvasRenderingContext2D, Box>()
  window.__canvas = texts
  window.__changes = 0

  // The same numbers every run, for stories that make up data.
  let seed = 1
  Math.random = () => {
    seed = (seed * 16807) % 2147483647
    return (seed - 1) / 2147483646
  }

  const toCanvas = (
    ctx: CanvasRenderingContext2D,
    x0: number,
    y0: number,
    x1: number,
    y1: number,
  ): Box => {
    const m = ctx.getTransform()
    const xs = [m.a * x0 + m.c * y0, m.a * x1 + m.c * y0, m.a * x0 + m.c * y1, m.a * x1 + m.c * y1]
    const ys = [m.b * x0 + m.d * y0, m.b * x1 + m.d * y0, m.b * x0 + m.d * y1, m.b * x1 + m.d * y1]
    return [
      Math.min(...xs) + m.e,
      Math.min(...ys) + m.f,
      Math.max(...xs) + m.e,
      Math.max(...ys) + m.f,
    ]
  }
  const forgetIfWhole = (ctx: CanvasRenderingContext2D, box: Box) => {
    const { width, height } = ctx.canvas
    if (box[0] <= 1 && box[1] <= 1 && box[2] >= width - 1 && box[3] >= height - 1)
      texts.delete(ctx.canvas)
  }

  const fillText = context.fillText
  context.fillText = function (text, x, y, maxWidth) {
    const m = this.measureText(text)
    const box = toCanvas(
      this,
      x - m.actualBoundingBoxLeft,
      y - m.actualBoundingBoxAscent,
      x + m.actualBoundingBoxRight,
      y + m.actualBoundingBoxDescent,
    )
    const px = Number(/(\d+(?:\.\d+)?)px/.exec(this.font)?.[1] ?? 0)
    const pill = pills.get(this)
    const cx = (box[0] + box[2]) / 2
    const cy = (box[1] + box[3]) / 2
    const wave = !!pill && cx > pill[0] && cx < pill[2] && cy > pill[1] && cy < pill[3]
    const list = texts.get(this.canvas)
    const entry = { text, box, size: px * Math.abs(this.getTransform().d), wave }
    if (list) list.push(entry)
    else texts.set(this.canvas, [entry])
    window.__changes++
    if (maxWidth === undefined) fillText.call(this, text, x, y)
    else fillText.call(this, text, x, y, maxWidth)
  }

  for (const name of ['clearRect', 'fillRect'] as const) {
    const original = context[name]
    context[name] = function (x, y, w, h) {
      // A see-through fill over the whole canvas leaves what is under it readable.
      const fill = String(this.fillStyle)
      const solid = name === 'clearRect' || !fill.startsWith('rgba')
      if (solid) forgetIfWhole(this, toCanvas(this, x, y, x + w, y + h))
      original.call(this, x, y, w, h)
    }
  }
  const beginPath = context.beginPath
  context.beginPath = function () {
    pills.delete(this)
    beginPath.call(this)
  }
  const roundRect = context.roundRect
  context.roundRect = function (x, y, w, h, radius) {
    if (h === PILL && radius === PILL / 2) pills.set(this, toCanvas(this, x, y, x + w, y + h))
    roundRect.call(this, x, y, w, h, radius)
  }
  // Setting a canvas's size empties it without a call on its context.
  for (const side of ['width', 'height'] as const) {
    const property = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, side)!
    Object.defineProperty(HTMLCanvasElement.prototype, side, {
      ...property,
      set(this: HTMLCanvasElement, value: number) {
        texts.delete(this)
        property.set!.call(this, value)
      },
    })
  }

  new MutationObserver((changes) => {
    window.__changes += changes.length
  }).observe(document, { subtree: true, childList: true, attributes: true, characterData: true })
}
