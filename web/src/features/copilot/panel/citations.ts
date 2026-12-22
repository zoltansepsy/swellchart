import type { CopilotRef, RefKind } from '@/lib/copilot'

export type CitationPart = { ref: CopilotRef } | { text: string }

const ID = String.raw`[A-Za-z0-9](?:[A-Za-z0-9@._:-]{0,98}[A-Za-z0-9])?`
const NAMED = new RegExp(String.raw`^\s*(scenario|gap|plan)\s+(${ID})\s*$`, 'i')
const BARE = new RegExp(String.raw`^\s*(${ID})\s*$`)

/** An id without its word must look like the kind before it: "1w" is not a count. */
const LOOKS_LIKE: Record<RefKind, RegExp> = {
  scenario: /^(?=.*\d).+-.+$/,
  gap: /^\d+$/,
  plan: /^\d+$/,
}

/**
 * What is between a pair of square brackets: "gap 4512", or a list such as
 * "scenario btc-1w-000001, btc-1d-000001" or "scenario btc-1d-000002, and the matching 1w counts".
 * Null when it does not start with a kind and an id. Parts that are not ids come back as written.
 */
export function parseCitation(inner: string): CitationPart[] | null {
  let kind: RefKind | null = null
  const parts: CitationPart[] = []
  for (const segment of inner.split(',')) {
    const named = NAMED.exec(segment)
    if (named && /\d/.test(named[2]!)) {
      kind = named[1]!.toLowerCase() as RefKind
      parts.push({ ref: { kind, id: named[2]! } })
      continue
    }
    if (!kind) return null
    const bare: RegExpExecArray | null = BARE.exec(segment)
    if (bare && LOOKS_LIKE[kind].test(bare[1]!)) parts.push({ ref: { kind, id: bare[1]! } })
    else parts.push({ text: segment })
  }
  return parts
}
