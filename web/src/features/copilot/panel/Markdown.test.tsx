import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { Markdown } from '@/features/copilot/panel/Markdown'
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
