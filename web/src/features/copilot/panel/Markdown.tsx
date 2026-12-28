import { memo } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'

import { CitationChip } from '@/features/copilot/panel/CitationChip'
import { maskMarkdown, remarkCitations } from '@/features/copilot/panel/remarkCitations'
import type { RefKind } from '@/lib/copilot'

// No `a`, `img` or `input`: a link becomes its text, an image disappears. Raw HTML stays text.
const ALLOWED = [
  ...['p', 'strong', 'em', 'del', 'ul', 'ol', 'li', 'code', 'pre', 'blockquote', 'hr', 'br'],
  ...['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'cite'],
]

const Heading: Components['h1'] = ({ children }) => (
  <h4 className="pt-1 font-semibold">{children}</h4>
)

const SCROLLS =
  'max-w-full overflow-x-auto rounded-md border outline-none focus-visible:ring-3 focus-visible:ring-ring/50'

const COMPONENTS: Components = {
  h1: Heading,
  h2: Heading,
  h3: Heading,
  h4: Heading,
  h5: Heading,
  h6: Heading,
  ul: ({ children }) => <ul className="list-disc space-y-1 pl-5">{children}</ul>,
  ol: ({ children, start }) => (
    <ol start={start} className="list-decimal space-y-1 pl-5">
      {children}
    </ol>
  ),
  li: ({ children, value }) => (
    <li value={value} className="space-y-1">
      {children}
    </li>
  ),
  blockquote: ({ children }) => (
    <blockquote className="border-l-2 pl-3 text-muted-foreground">{children}</blockquote>
  ),
  code: ({ children }) => (
    <code className="rounded-sm bg-muted px-1 font-mono text-xs">{children}</code>
  ),
  pre: ({ children }) => (
    <div role="region" aria-label="Code" tabIndex={0} data-scrolls className={SCROLLS}>
      <pre className="p-2">{children}</pre>
    </div>
  ),
  table: ({ children }) => (
    <div role="region" aria-label="Table" tabIndex={0} data-scrolls className={SCROLLS}>
      <table className="w-full text-left text-xs">{children}</table>
    </div>
  ),
  th: ({ children }) => <th className="border-b px-2 py-1 font-medium">{children}</th>,
  // On touch a chip is taller than its line: the cells beside it are centred on it.
  td: ({ children }) => (
    <td className="border-b px-2 py-1 align-top max-md:align-middle pointer-coarse:align-middle">
      {children}
    </td>
  ),
  cite: ({ node }) => (
    <CitationChip
      kind={node!.properties.dataKind as RefKind}
      id={String(node!.properties.dataId)}
    />
  ),
}

/**
 * An answer as safe markdown: the only interactive things in it are citations. Memoised, as parsing
 * every message on each keystroke would be slow.
 */
export const Markdown = memo(function Markdown({ content }: { content: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-2 text-sm break-words tabular-nums">
      <ReactMarkdown
        remarkPlugins={[[remarkGfm, { singleTilde: false }], remarkCitations]}
        allowedElements={ALLOWED}
        unwrapDisallowed
        components={COMPONENTS}
      >
        {maskMarkdown(content)}
      </ReactMarkdown>
    </div>
  )
})
