import { useCountActions } from '@/features/scenarios/actions'
import type { ScenarioDetail } from '@/features/scenarios/api'
import { DIRECTION_ARROW, scenarioTitle } from '@/features/scenarios/format'
import { RankBadge } from '@/features/scenarios/RankBadge'
import { WaveText } from '@/features/scenarios/WaveText'
import { nextMove, treeRows } from '@/features/scenarios/tree'
import { Button } from '@/components/ui/button'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

/** Where a count sits in its tree of parent and child counts, with the two ways to study it. */
export function ScenarioTreeSection({
  detail,
  current,
}: {
  detail: ScenarioDetail
  current: boolean
}) {
  const actions = useCountActions()
  const desktop = useUi((s) => s.layoutMode === 'desktop')
  const { rows, hiddenChildren } = treeRows(detail)
  const score = detail.tree?.score ?? null
  const empty = rows.length === 1
  const s = detail.scenario
  // A backend older than #22 sends no tree: there is nothing to say about one.
  if (detail.tree === undefined) return null

  return (
    <section aria-labelledby="scenario-tree" className="flex flex-col gap-2">
      <h4 id="scenario-tree" className="text-sm font-medium">
        Tree
      </h4>
      {empty ? (
        <p className="text-sm text-muted-foreground">No parent or child counts are stored.</p>
      ) : (
        <ol aria-label="Tree of counts" className="flex flex-col gap-1">
          {rows.map(({ scenario, depth, role }) => (
            <li
              key={scenario.scenario_id}
              style={{ paddingInlineStart: `${depth * 12}px` }}
              aria-current={role === 'self' ? 'true' : undefined}
            >
              <button
                type="button"
                disabled={role === 'self'}
                onClick={() =>
                  useUi.getState().select({ kind: 'scenario', id: scenario.scenario_id })
                }
                className={cn(
                  'flex w-full items-center gap-2 rounded-md px-2 py-1 text-left text-sm',
                  role === 'self' ? 'bg-muted font-medium' : 'hover:bg-muted/60',
                )}
              >
                <RankBadge rank={scenario.rank} />
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate">{scenarioTitle(scenario)}</span>
                    <span className="price text-xs text-muted-foreground">
                      {scenario.timeframe}
                    </span>
                    {role === 'self' && (
                      <span className="text-xs text-muted-foreground">this count</span>
                    )}
                  </span>
                  <span className="text-xs font-normal text-muted-foreground">
                    <WaveText text={scenario.position} degree={scenario.degree} capital />
                  </span>
                  <span className="text-xs font-normal">
                    next <span aria-hidden>{DIRECTION_ARROW[nextMove(scenario)]}</span>{' '}
                    {nextMove(scenario)}
                  </span>
                </span>
              </button>
            </li>
          ))}
          {hiddenChildren > 0 && (
            <li className="px-2 text-xs text-muted-foreground">+{hiddenChildren} more</li>
          )}
        </ol>
      )}
      {(!current || score !== null) && (
        <p className="text-xs text-muted-foreground">
          {current && score !== null
            ? `Tree score ${score.toFixed(2)} — a ranking, not a probability`
            : 'Not current, so it is in no tree now.'}
        </p>
      )}
      {current && s.rank != null && (
        <div className="flex flex-wrap gap-2">
          {desktop && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                useUi.getState().setChartLayout('grid')
                actions.showOnChart(s)
              }}
            >
              Show on the 2 × 2 grid
            </Button>
          )}
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              actions.showOnChart(s)
              useReplay.getState().start(s.instrument, Date.now() / 1000)
            }}
          >
            Replay this count
          </Button>
        </div>
      )}
    </section>
  )
}
