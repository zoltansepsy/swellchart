/*
 * Runs in the page (`page.evaluate`), so it has to be one self-contained function. It returns every
 * text a person could see or scroll to, from the page and from the canvases, in page coordinates.
 */

import type { PageText, TextPage } from './rules.ts'

export function collect(): TextPage {
  type Box = [number, number, number, number]
  const items: PageText[] = []
  const styles = new Map<Element, CSSStyleDeclaration>()
  const style = (el: Element) => {
    let s = styles.get(el)
    if (!s) styles.set(el, (s = getComputedStyle(el)))
    return s
  }
  const cross = (a: Box, b: Box): Box | null => {
    const box: Box = [
      Math.max(a[0], b[0]),
      Math.max(a[1], b[1]),
      Math.min(a[2], b[2]),
      Math.min(a[3], b[3]),
    ]
    return box[2] - box[0] > 1 && box[3] - box[1] > 2 ? box : null
  }
  const inPage = (b: Box): Box => [b[0] + scrollX, b[1] + scrollY, b[2] + scrollX, b[3] + scrollY]

  // Hit testing skips `pointer-events: none`, which the legend and others use.
  const hit = document.createElement('style')
  hit.textContent = '*{pointer-events:auto!important}'
  document.head.append(hit)

  const opaque = (el: Element) => {
    const color = style(el).backgroundColor
    if (color === 'transparent') return false
    const slash = /\/\s*([\d.]+)(%?)\s*\)/.exec(color)
    if (slash) return Number(slash[1]) / (slash[2] ? 100 : 1) >= 0.95
    const rgba = /^rgba\([^,]+,[^,]+,[^,]+,\s*([\d.]+)\)/.exec(color)
    return rgba ? Number(rgba[1]) >= 0.95 : true
  }
  /** An open sheet, dialog, popover or panel: it hides what is under it. */
  const isLayer = (el: Element) => {
    if (!opaque(el)) return false
    if (el.matches('[role=dialog],[role=alertdialog],[role=menu],[role=listbox],[role=tooltip]'))
      return true
    const position = style(el).position
    if (!['fixed', 'absolute', 'sticky'].includes(position)) return false
    const r = el.getBoundingClientRect()
    // A bar that stays put while the page scrolls under it is low; a floating chip is not a layer.
    return r.width >= 160 && r.height >= (position === 'absolute' ? 100 : 32)
  }
  /** The layer over `owner` at a point, if there is one. */
  const layerAt = (owner: Element, x: number, y: number) => {
    for (const top of document.elementsFromPoint(x, y)) {
      if (top === owner || owner.contains(top) || top.contains(owner)) return null
      for (let a: Element | null = top; a && !a.contains(owner); a = a.parentElement)
        if (isLayer(a)) return a
    }
    return null
  }
  /**
   * Nothing when the middle of the text is under a layer; otherwise the text, without an end that
   * a layer covers (a chart label running under an open panel).
   */
  const uncovered = (owner: Element, box: Box): Box | null => {
    const y = (box[1] + box[3]) / 2
    if (layerAt(owner, (box[0] + box[2]) / 2, y)) return null
    const [left, top, right, bottom] = box
    const before = layerAt(owner, left + 1, y)?.getBoundingClientRect().right ?? left
    const after = layerAt(owner, right - 1, y)?.getBoundingClientRect().left ?? right
    return [Math.max(left, before), top, Math.min(right, after), bottom]
  }

  /** What the element's ancestors leave of it, and which of them cut without a scroll bar. */
  const clips = (el: Element) => {
    const all: {
      box: Box
      x: boolean
      y: boolean
      hardX: boolean
      hardY: boolean
      /** For a box that scrolls up and down: where its content starts and how tall both are. */
      list: { top: number; height: number; view: number }
    }[] = []
    let gone = false
    let escaping = false
    for (let a: Element | null = el; a && a !== document.body; a = a.parentElement) {
      const s = style(a)
      const r = a.getBoundingClientRect()
      if (+s.opacity < 0.05 || s.visibility === 'hidden') gone = true
      // Text for screen readers only.
      if (s.clipPath === 'inset(50%)' || (s.overflow === 'hidden' && r.width <= 1)) gone = true
      if (escaping && s.position === 'static') continue
      escaping = s.position === 'absolute'
      const x = s.overflowX !== 'visible'
      const y = s.overflowY !== 'visible'
      if (x || y) {
        const hard = (v: string) => v === 'hidden' || v === 'clip'
        all.push({
          box: [r.left, r.top, r.right, r.bottom],
          x,
          y,
          hardX: hard(s.overflowX),
          hardY: hard(s.overflowY),
          list: {
            top: r.top + a.clientTop - a.scrollTop,
            height: a.scrollHeight,
            view: a.clientHeight,
          },
        })
      }
      if (s.position === 'fixed') break
    }
    return { all, gone }
  }

  const add = (
    el: Element,
    text: string,
    lines: Box[],
    glyphs: Box[],
    rest: Pick<PageText, 'size' | 'axis' | 'wave' | 'labelled' | 'canvas' | 'layer'>,
    ownBounds: Box | null,
  ) => {
    const { all, gone } = clips(el)
    if (gone) return
    const scrolls = el.closest('[data-scrolls]') !== null
    const unit = items.length
    // A line that `overflow: hidden` leaves out entirely, while another shows: the text is cut.
    let hidden = false
    lines.forEach((line, i) => {
      const glyph = glyphs[i]!
      let visible: Box | null = ownBounds ? cross(glyph, ownBounds) : glyph
      let reachable = visible !== null
      let cut =
        ownBounds !== null &&
        (glyph[0] < ownBounds[0] - 0.5 ||
          glyph[1] < ownBounds[1] - 0.5 ||
          glyph[2] > ownBounds[2] + 0.5 ||
          glyph[3] > ownBounds[3] + 0.5)
      // Scrolled out of a list: what the boxes around the list cut off is then no matter.
      let scrolledX = false
      let scrolledY = false
      // A list that scrolls and stands across the line: its top and bottom edge.
      let across: [number, number] | null = null
      for (const c of all) {
        const [left, top, right, bottom] = c.box
        const outX = c.x && (glyph[2] <= left + 1 || glyph[0] >= right - 1)
        const outY = c.y && (glyph[3] <= top + 1 || glyph[1] >= bottom - 1)
        const scrolledBefore = scrolledY
        if ((outX && c.hardX && !scrolledX) || (outY && c.hardY && !scrolledY)) reachable = false
        scrolledX ||= outX && !c.hardX
        scrolledY ||= outY && !c.hardY
        if (c.x && !outX && !scrolls && (glyph[2] > right + 1.5 || glyph[0] < left - 1.5))
          cut = true
        // Cut at the top or bottom of a list that scrolls is only where the scrolling stands.
        // The same for a box around that list, as long as it leaves the whole list in sight.
        if (c.hardY && !outY && !scrolledBefore) {
          const below = glyph[3] > bottom + 1.5 && !(across && bottom >= across[1] - 1)
          const above = glyph[1] < top - 1.5 && !(across && top <= across[0] + 1)
          if (below || above) cut = true
        }
        // A list only excuses a line that scrolling can bring into sight as a whole: not one taller
        // than the list (a strip that scrolls sideways is one too), nor one before its start.
        if (c.y && !c.hardY && !scrolledBefore) {
          if (glyph[3] > bottom + 1.5 || glyph[1] < top - 1.5) {
            const inReach =
              c.list.view >= glyph[3] - glyph[1] &&
              glyph[1] >= c.list.top - 1.5 &&
              glyph[3] <= c.list.top + c.list.height + 1.5
            if (!inReach) cut = true
            else if (!outY) across = [top, bottom]
          }
        }
        if (visible)
          visible = cross(visible, [
            c.x ? left : -Infinity,
            c.y ? top : -Infinity,
            c.x ? right : Infinity,
            c.y ? bottom : Infinity,
          ])
      }
      if (!reachable) {
        hidden = true
        return
      }
      const open = uncovered(el, visible ?? glyph)
      if (!open) return
      if (visible) visible = open
      items.push({
        ...rest,
        text,
        unit,
        cut,
        box: inPage(glyph),
        line: inPage(line),
        visible: visible && inPage(visible),
      })
    })
    const shownLines = items.filter((i) => i.unit === unit)
    if (hidden && shownLines.length && !shownLines.some((i) => i.cut)) shownLines.at(-1)!.cut = true
  }

  const shown = (el: Element | null | undefined) => {
    if (!el) return false
    const r = el.getBoundingClientRect()
    return r.width > 1 && r.height > 1 && style(el).visibility !== 'hidden' && !!el.textContent
  }
  /** A number whose name the markup gives: a `dt`, a column or row head, or an axis or time. */
  const labelled = (el: Element) => {
    if (el.closest('[data-axis],time,kbd,input')) return true
    const dd = el.closest('dd')
    if (dd) {
      for (let at: Element | null = dd; at && at.tagName !== 'DL'; at = at.parentElement)
        for (let p = at.previousElementSibling; p; p = p.previousElementSibling)
          if (p.tagName === 'DT') return shown(p)
    }
    const cell = el.closest('td,[role=cell],[role=gridcell]')
    const table = cell?.closest('table,[role=table],[role=grid]')
    if (!cell || !table) return false
    const row = cell.closest('tr,[role=row]')
    if (shown(row?.querySelector('th,[role=rowheader]'))) return true
    const span = (c: Element) => (c as HTMLTableCellElement).colSpan || 1
    let column = 0
    for (let p = cell.previousElementSibling; p; p = p.previousElementSibling) column += span(p)
    for (const head of table.querySelectorAll('thead tr,[role=row]')) {
      let at = 0
      for (const th of head.children) {
        if (at <= column && column < at + span(th) && th.matches('th,[role=columnheader]'))
          if (shown(th)) return true
        at += span(th)
      }
    }
    return false
  }

  const range = document.createRange()
  for (const el of document.body.querySelectorAll('*')) {
    if (el.matches('script,style,noscript')) continue
    // Neighbouring text nodes of one element ("{n} of {m}") are one text.
    let run: Text[] = []
    const flush = () => {
      const nodes = run
      run = []
      const text = nodes
        .map((n) => n.data)
        .join('')
        .replace(/\s+/g, ' ')
        .trim()
      if (!text) return
      range.setStart(nodes[0]!, 0)
      range.setEnd(nodes.at(-1)!, nodes.at(-1)!.length)
      const s = style(el)
      // Also false inside a closed `details`, whose text still has boxes.
      if (s.display !== 'contents' && !el.checkVisibility({ visibilityProperty: true })) return
      const size = parseFloat(s.fontSize)
      // One box per line: a run of several nodes gives several rectangles on the same line.
      const lines: Box[] = []
      for (const r of range.getClientRects()) {
        if (r.width <= 1 || r.height <= 1) continue
        const last = lines.at(-1)
        if (last && Math.abs(last[1] - r.top) < 2 && Math.abs(last[3] - r.bottom) < 2) {
          last[0] = Math.min(last[0], r.left)
          last[2] = Math.max(last[2], r.right)
        } else lines.push([r.left, r.top, r.right, r.bottom])
      }
      // The glyphs are about three quarters of the size; the rest of the line box is leading.
      const glyphs = lines.map((l): Box => {
        const pad = Math.max(0, (l[3] - l[1] - size * 0.75) / 2)
        return [l[0], l[1] + pad, l[2], l[3] - pad]
      })
      const axis = el.closest('[data-axis]') !== null
      const names = { size, axis, wave: false, canvas: false, layer: null }
      add(el, text, lines, glyphs, { ...names, labelled: labelled(el) }, null)
    }
    for (const node of el.childNodes) {
      if (node instanceof Text) run.push(node)
      else if (node.nodeType !== Node.COMMENT_NODE) flush()
    }
    flush()
  }

  let layer = 0
  for (const [canvas, list] of window.__canvas) {
    layer++
    if (!canvas.isConnected || !canvas.width || !canvas.height) continue
    const r = canvas.getBoundingClientRect()
    if (r.width <= 1 || r.height <= 1) continue
    const sx = r.width / canvas.width
    const sy = r.height / canvas.height
    // Lightweight Charts lays its canvases out in a table: the price axes in the outer columns,
    // the time axis in the last row.
    const cell = canvas.closest('.tv-lightweight-charts td') as HTMLTableCellElement | null
    const row = cell?.parentElement as HTMLTableRowElement | undefined
    const axis =
      canvas.closest('[data-axis]') !== null ||
      (!!row && (cell!.cellIndex !== 1 || !row.nextElementSibling))
    for (const t of list) {
      const box: Box = [
        r.left + t.box[0] * sx,
        r.top + t.box[1] * sy,
        r.left + t.box[2] * sx,
        r.top + t.box[3] * sy,
      ]
      if (!t.text.trim()) continue
      add(
        canvas,
        t.text,
        [box],
        [box],
        { size: t.size * sy, axis, wave: t.wave, labelled: false, canvas: true, layer },
        [r.left, r.top, r.right, r.bottom],
      )
    }
  }

  hit.remove()
  const root = document.documentElement
  return { items, width: root.clientWidth, scrollWidth: root.scrollWidth }
}
