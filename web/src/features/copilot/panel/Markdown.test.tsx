import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { Markdown } from '@/features/copilot/panel/Markdown'
import { maskMarkdown } from '@/features/copilot/panel/remarkCitations'
import { REPLY_TEXT } from '@/test/copilotFixtures'

const chips = () => screen.queryAllByRole('button').map((b) => b.textContent)
const show = (content: string) => render(<Markdown content={content} />).container

describe('Markdown', () => {
  it('renders an answer: headings, lists, tables and a chip for every citation', () => {
    const container = show(REPLY_TEXT)
    expect(chips()).toEqual([
      '1d #1',
      'Gap 4520',
      'Gap 4520',
      'Gap 4512',
      '1w #1',
      '1d #1',
      '4h #1',
    ])
    expect(screen.getByRole('region', { name: 'Table' })).toBeInTheDocument()
    expect(container.querySelector('h4')).toHaveTextContent('Open CME gaps')
    expect(container.querySelector('ul ul li')).toHaveTextContent('Past 93,000')
    expect(container).toHaveTextContent('wave ③ in progress')
    expect(container).not.toHaveTextContent('[')
  })

  it('keeps the words of a bracket that also holds text', () => {
    const container = show('Below [scenario btc-1d-000002, and the matching 1w, 4h counts].')
    expect(container).toHaveTextContent('Below [1d #2, and the matching 1w, 4h counts].')
    expect(chips()).toEqual(['1d #2'])
  })

  it('shows HTML as text and never makes a link or an image', () => {
    const container = show(
      [
        '<script>alert(1)</script>',
        '',
        'a <img src=x onerror=alert(1)> b',
        '',
        '![x](http://evil.test/a.png) [y](javascript:alert(1)) [z](https://evil.test) https://evil.test <https://evil.test>',
        '',
        '[note]: http://evil.test',
      ].join('\n'),
    )
    expect(container.querySelector('a, img, script, input')).toBeNull()
    expect(container).toHaveTextContent('<script>alert(1)</script>')
    expect(container).toHaveTextContent('<img src=x onerror=alert(1)>')
    expect(container).toHaveTextContent('[y](javascript:alert(1))')
    expect(container).toHaveTextContent('[note]: http://evil.test')
  })

  it('makes chips where the model puts citations', () => {
    show('**[gap 1]** and `[gap 2]`\n\n- [gap 3](http://x.test)\n\n[gap 4]: here')
    expect(chips()).toEqual(['Gap 1', 'Gap 2', 'Gap 3', 'Gap 4'])
  })

  it('leaves what is not a citation exactly as written', () => {
    const text = '[removed](x), [gap], - [ ] task, `a[0]`'
    const container = show(`${text}\n\n\`\`\`\n[gap 1]\n\`\`\``)
    expect(container.querySelector('p')).toHaveTextContent('[removed](x), [gap], - [ ] task, a[0]')
    expect(container.querySelector('pre')).toHaveTextContent('[gap 1]')
    expect(chips()).toEqual([])
  })
})

/** The characters that carry a figure: digits, signs and comparisons. */
const figures = (text: string) => text.replace(/[^0-9+\-−*<>≤≥=]/g, '')

/** What a source says, without the marks that only format it. */
const said = (source: string) =>
  source
    .replace(/^\|[\s|:-]*-[\s|:-]*$/gm, '')
    .replace(/^[ \t]*(-{3,}|={3,}|\*{3,})[ \t]*$/gm, '')
    .replace(/^([ \t>]*)(?:[-*][ \t]+)+/gm, '$1')
    // Stars that only mark emphasis: not those between operands.
    .replace(/(?<![\p{L}\p{N}%)*])(\*{1,2})(?=\S)(.*?)(?<=\S)\1(?![\p{N}*])/gu, '$2')
    // A quote mark is formatting only on a line with no figure.
    .replace(/^> (?=[A-Za-z][^0-9\n]*$)/gm, '')
    .replace(/<(https?:[^>\s]*)>/g, '$1')
    .replaceAll('&lt;', '<')
    .replaceAll('&gt;', '>')
    .replaceAll('&amp;', '&')

/** What is on screen, with the numbers the browser draws for a numbered list. */
function shown(node: Node): string {
  if (node instanceof HTMLOListElement) {
    let number = node.start - 1
    return [...node.children]
      .map((item) => {
        number = item.hasAttribute('value') ? Number(item.getAttribute('value')) : number + 1
        return `${number} ${shown(item)}`
      })
      .join(' ')
  }
  if (node.nodeType === Node.TEXT_NODE) return node.textContent ?? ''
  return [...node.childNodes].map(shown).join('')
}

const NASTY = [
  '| Gap | Zone |\n|---|---|\n| 4512 | 102,600 | 102,900 |',
  '| a | b | c |\n|---|---|---|\n| 1 |\n| 2 | -3 | +4 | 5 |',
  '> 96,000: bullish',
  '- > 96,000: bullish\n- < 93,000: bearish',
  '1. > 5\n2. >= 96,000',
  '> > 4 and > **96,000**',
  '>$96,000\n>-5%\n> (≥ 3)',
  '6,000*1.618*2',
  '(1+2)*3*4 and 5**2**3',
  '_1_ and 1_000_000 and ~5, ~6 and ~~100~~',
  '```entry 103.8\nstop 99\n```',
  '~~~ 4h >= 96,000\n> 5 * 2\n~~~',
  '1. one\n3. three\n7. seven',
  '3) a\n9) b',
  '1995. A year',
  '0. zero\n\ntext\n\n5. fifth\n5. again',
  '#1 count\n## 2. targets\n+2',
  '<https://example.test/a-1> and https://example.test/?x=1&y=<2',
  'As said[^1].\n\n[^1]: 96,000',
  '102,600\n---\n\n103\n===\n96',
  'line 1\\\n-2 line  \n+5',
  '+ 5% from here\n+ 6% after',
  '- 5 bullets\n- −3% down',
  '&lt; 96,000 &gt;= 5 &amp; 6',
  '<b>5</b> <= 6 < 7 > 3',
  '`>= 5*3*2` and `> 4`',
  '![1](2) [96,000](http://x.test/1)',
  '[103]: 104',
  '- > `96,000`: bullish',
  '- > BTC 96,000',
  '- + 5% from here',
  '+ $1,250 at the target',
  'wave ①*1.618*wave ②',
  '**98,500**-**99,000**',
  '**62%**(relative)',
  '4512. CME gap below',
  '- 98500. Past that, 99000',
  '98. a\n99. b\n100. c\n101) d',
  '*Target = 6,000*1.618 = 9,708*',
  '*Note: 5*3',
  'equity*risk*0.01',
]

/** Every way of opening a block with a sign, before plain, marked and worded figures. */
const VARIANTS = ['', '- ', '1. ', '* ', '> ', '  - ', '- - '].flatMap((nest) =>
  ['>', '+'].flatMap((mark) =>
    ['', ' '].flatMap((space) =>
      ['96,000', '`96,000`', '**96,000**', '*96,000*', 'BTC 96,000', '$1,250'].map(
        (figure) => `${nest}${mark}${space}${figure}: bullish`,
      ),
    ),
  ),
)

const BOLD = ['**98,500**-**99,000**', '**62%**(relative)', '**5** and **6**', '*7*-*8*']

describe('figures', () => {
  it('are all on screen, in order, whatever markdown would make of them', () => {
    const lost = [...NASTY, ...VARIANTS].filter((source) => {
      const { container, unmount } = render(<Markdown content={source} />)
      const same = figures(shown(container)) === figures(said(source))
      unmount()
      return !same
    })
    expect(lost).toEqual([])
  })

  it.each(BOLD)('keeps the emphasis of %s', (source) => {
    expect(show(source)).not.toHaveTextContent('*')
  })

  // jsdom draws nothing, so this reads what is parsed: a number of three digits or more would be
  // cut off left of the text.
  it('never numbers a list item with more than two digits', () => {
    const container = show('4512. CME gap below\n\n- 98500. Past that\n\n99. a\n100. b')
    const numbers = [...container.querySelectorAll('ol')].flatMap((list) =>
      [...list.children].map((item) => item.getAttribute('value')),
    )
    expect(numbers).toEqual(['99'])
    expect(maskMarkdown('4512. CME gap below')).not.toMatch(/^\d+\./)
  })

  // As the model words a calibrated figure, with the ids the tools give.
  it('shows a calibrated probability with its sample and interval, and cites the count', () => {
    const container = show(
      '- **Leading count** [scenario btcusdt-binance-spot-1d-000123]: calibrated probability **58%** ' +
        '(n = 142, interval 50%–66%); relative likelihood 62%.',
    )
    expect(container.querySelector('li')).toHaveTextContent(
      'Leading count 1d #123: calibrated probability 58% (n = 142, interval 50%–66%); relative likelihood 62%.',
    )
    expect(chips()).toEqual(['1d #123'])
  })

  it('leaves the formatting that hides none', () => {
    const container = show('> A note\n\n**2** of *three*\n\n+ bullet')
    expect(container.querySelector('blockquote')).toHaveTextContent('A note')
    expect(container.querySelector('strong')).toHaveTextContent('2')
    expect(container.querySelector('em')).toHaveTextContent('three')
    expect(container.querySelector('li')).toHaveTextContent('bullet')
  })
})

/** A seeded generator, so a failure repeats. */
function seeded(seed: number) {
  let state = seed
  return <T,>(of: T[]): T => {
    state = (state * 48271) % 2147483647
    return of[state % of.length]!
  }
}

/** What is written, and what must show for it. */
type Piece = [source: string, visible: string]

const FIGURES = [
  '102,600',
  '93,000-98,500',
  '102,600–102,900',
  '14:00',
  '4h',
  '+7.88%',
  '250',
  '0.618',
]
const OTHERS = [
  ...FIGURES,
  '950',
  'fill target 91,250',
  'entry 103,800',
  'mid-2025',
  's-9',
  '45x2',
  'above',
]
const NAMED: Piece[] = [
  ['gap 4512', 'Gap 4512'],
  ['plan 17', 'Plan 17'],
  ['scenario btc-1d-000001', '1d #1'],
]

function bracket(pick: ReturnType<typeof seeded>): Piece {
  const others: Piece[] = OTHERS.map((t) => [t, t])
  // Not starting with an id: not a citation, so it stays exactly as written.
  if (pick([false, false, false, true])) {
    const inner = `${pick([...OTHERS, 'removed', 'gap 102,600'])}, ${pick(OTHERS)}`
    return [`[${inner}]`, `[${inner}]`]
  }
  const first = pick(NAMED)
  const rest = Array.from({ length: pick([0, 1, 2, 3]) }, () => pick([...NAMED, ...others]))
  const parts = [first, ...rest]
  if (rest.every((p) => NAMED.includes(p))) {
    return [`[${parts.map((p) => p[0]).join(', ')}]`, parts.map((p) => p[1]).join(' ')]
  }
  return [`[${parts.map((p) => p[0]).join(', ')}]`, `[${parts.map((p) => p[1]).join(', ')}]`]
}

describe('citations among figures', () => {
  it('never turns a price into a chip or changes any other text', () => {
    const pick = seeded(7)
    const wrong: string[] = []
    for (let i = 0; i < 300; i++) {
      const pieces: Piece[] = Array.from({ length: pick([1, 2, 3, 4]) }, () => {
        const figure = pick(FIGURES)
        return pick([true, false]) ? [figure, figure] : bracket(pick)
      })
      const source = `At ${pieces.map((p) => p[0]).join(' and ')}.`
      const { container, unmount } = render(<Markdown content={source} />)
      const visible = `At ${pieces.map((p) => p[1]).join(' and ')}.`
      if (container.textContent !== visible) wrong.push(`${source} → ${container.textContent}`)
      unmount()
    }
    expect(wrong).toEqual([])
  })
})
