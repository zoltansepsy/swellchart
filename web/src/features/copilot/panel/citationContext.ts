import { createContext } from 'react'

import type { CopilotRef } from '@/lib/copilot'

/** What the chips of one message do, and how their lookups went. */
export interface Citations {
  open: (ref: CopilotRef) => void
  /** refKey of the one being looked up. */
  busy: string | null
  /** refKeys that were looked up and do not exist. */
  missing: ReadonlySet<string>
}

export const refKey = ({ kind, id }: CopilotRef) => `${kind} ${id}`

export const CitationContext = createContext<Citations | null>(null)
