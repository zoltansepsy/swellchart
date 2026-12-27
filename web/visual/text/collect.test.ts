// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { collect } from './collect.ts'

/**
 * The page lays nothing out here, so each element says where it is: `data-box` is
 * "left top right bottom", `data-scroll` "scrollTop scrollHeight clientHeight", and a text stands
 * on one line, at its element's `data-text`.
 */
const numbers = (el: Element, name: string) => el.getAttribute(name)?.split(' ').map(Number)
const rect = (box: number[] = [0, 0, 0, 0]) =>
  new DOMRect(box[0], box[1], box[2]! - box[0]!, box[3]! - box[1]!)

beforeEach(() => {
  window.__canvas = new Map()
  Element.prototype.checkVisibility = () => true
  document.elementsFromPoint = () => []
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    return rect(numbers(this, 'data-box'))
  })
  // jsdom has no boxes for ranges at all.
  Range.prototype.getClientRects = function (this: Range) {
    const box = numbers(this.startContainer.parentElement!, 'data-text')
    return (box ? [rect(box)] : []) as unknown as DOMRectList
  }
  for (const [property, index] of [
    ['scrollTop', 0],
    ['scrollHeight', 1],
    ['clientHeight', 2],
  ] as const) {
    vi.spyOn(Element.prototype, property, 'get').mockImplementation(function (this: Element) {
      return numbers(this, 'data-scroll')?.[index] ?? 0
    })
  }
})
afterEach(() => {
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

/** A list 100 px tall inside a box that hides what leaves it, both ending at 100. */
function cut(line: [number, number], scroll = '0 200 100', list = '0 0 200 100') {
  document.body.innerHTML = `
    <div style="overflow-x: hidden; overflow-y: hidden; font-size: 12px" data-box="0 0 200 100">
      <div style="overflow-x: auto; overflow-y: auto; font-size: 12px"
           data-box="${list}" data-scroll="${scroll}">
        <p style="font-size: 12px" data-text="0 ${line[0]} 50 ${line[1]}">Stop</p>
      </div>
    </div>`
  return collect().items.map((item) => item.cut)
}

describe('R2, what a list that scrolls excuses', () => {
  it('a line across its edge that scrolling brings into sight', () => {
    expect(cut([94, 110])).toEqual([false])
    // The same above, once the list was scrolled down.
    expect(cut([-6, 10], '50 200 100')).toEqual([false])
  })

  it('not a line taller than the list, as in a strip that scrolls sideways', () => {
    expect(cut([0, 24], '0 8 8', '0 0 200 8')).toEqual([true])
  })

  it('not a line before the start of the list, where nobody can scroll', () => {
    expect(cut([-6, 10])).toEqual([true])
    expect(cut([-30, -14])).toEqual([true])
  })
})
