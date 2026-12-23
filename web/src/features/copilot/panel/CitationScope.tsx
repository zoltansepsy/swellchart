import type { ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { CitationContext } from '@/features/copilot/panel/citationContext'
import { useOpenCitation, type CitationProblem } from '@/features/copilot/panel/useOpenCitation'
import { TOUCH_HEIGHT } from '@/features/copilot/touch'

const NOUN = { scenario: 'count', gap: 'gap', plan: 'plan' }

function words(problem: CitationProblem): string {
  if (problem.kind === 'missing') {
    return `This ${NOUN[problem.ref.kind]} was not found. It may be from an older analysis, or the copilot got the id wrong.`
  }
  return problem.kind === 'not-drawn' ? problem.reason : problem.text
}

/** Makes the chips inside one message work, and says under it why one could not be shown. */
export function CitationScope({ children }: { children: ReactNode }) {
  const { citations, problem, showDetails } = useOpenCitation()
  return (
    <CitationContext value={citations}>
      {children}
      {/* Always there, so the text is announced when it appears. */}
      <div role="status" className="text-xs text-muted-foreground empty:absolute">
        {problem && (
          <p>
            {words(problem)}{' '}
            {problem.kind === 'not-drawn' && (
              <Button
                variant="link"
                size="xs"
                className={TOUCH_HEIGHT}
                onClick={() => showDetails(problem.ref)}
              >
                Show details
              </Button>
            )}
          </p>
        )}
      </div>
    </CitationContext>
  )
}
