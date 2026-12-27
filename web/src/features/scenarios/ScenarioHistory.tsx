import { Fold } from '@/components/Fold'
import { ListSkeleton } from '@/components/Skeletons'
import type { ScenarioDetail } from '@/features/scenarios/api'
import {
  buildTimeline,
  describeChange,
  describeScenarioEvent,
  successorOf,
} from '@/features/scenarios/evolution'
import { invalidSide } from '@/features/scenarios/plain'
import { HISTORY_LIMIT } from '@/features/scenarios/api'
import { formatClock } from '@/lib/format'
import { useUi } from '@/stores/ui'

interface ScenarioHistoryProps {
  detail: ScenarioDetail
  /** Only the current snapshot is known; the history is still loading. */
  loading: boolean
  decimals: number
}

/** "How this count changed": what changed from one snapshot to the next, newest first. */
export function ScenarioHistory({ detail, loading, decimals }: ScenarioHistoryProps) {
  const { degree } = detail.scenario
  const entries = loading ? [] : buildTimeline(detail)
  return (
    <Fold
      id="count-changes"
      title="How this count changed"
      term="count-changes"
      pro="closed"
      summary={
        loading ? 'loading' : `${entries.length} ${entries.length === 1 ? 'change' : 'changes'}`
      }
    >
      {loading ? (
        <ListSkeleton rows={3} label="history" />
      ) : (
        <>
          <ol className="flex flex-col gap-2">
            {entries.map((entry, i) => {
              const sentences =
                entry.kind === 'snapshot'
                  ? entry.changes.map((c) => describeChange(c, degree, decimals))
                  : entry.kind === 'left'
                    ? ['Left the top 20']
                    : [
                        describeScenarioEvent(
                          entry.event,
                          degree,
                          decimals,
                          invalidSide(detail.scenario),
                        ),
                      ]
              return (
                <li key={`${entry.kind}-${entry.at}-${i}`} className="flex flex-col text-sm">
                  <time dateTime={entry.at} className="price text-xs text-muted-foreground">
                    {formatClock(entry.at)}
                  </time>
                  {sentences.filter(Boolean).map((text) => (
                    <span key={text}>{text}</span>
                  ))}
                  {entry.kind === 'event' && successorOf(entry.event) && (
                    <button
                      type="button"
                      className="self-start rounded-sm text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
                      onClick={() =>
                        useUi.getState().select({ kind: 'scenario', id: successorOf(entry.event)! })
                      }
                    >
                      Replaced by another count
                    </button>
                  )}
                </li>
              )
            })}
          </ol>
          {entries.length <= 1 && (
            <p className="text-sm text-muted-foreground">No changes since it was found</p>
          )}
          {detail.history_has_more && (
            <p className="text-xs text-muted-foreground">
              Showing the latest {HISTORY_LIMIT} snapshots
            </p>
          )}
        </>
      )}
    </Fold>
  )
}
