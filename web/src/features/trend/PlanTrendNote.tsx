import { useTrendHistory } from '@/features/trend/api'
import { isFlat, runAt } from '@/features/trend/text'

/**
 * Whether the trend filter was flat on the day of a long Bitcoin plan: one of the plan's warnings.
 * The history is as computed now, so it does not claim what the filter showed then.
 */
export function useFlatWhenPlanned(asOf: string): boolean {
  const { data } = useTrendHistory()
  const run = data && runAt(data, asOf)
  return !!run && isFlat(run.size_limit)
}
