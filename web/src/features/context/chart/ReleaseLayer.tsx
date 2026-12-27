import { useEffect, useMemo } from 'react'

import {
  useChart,
  useSeriesPrimitive,
  useSpots,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import { useMarks, type MarkSource } from '@/features/chart/overlays/marks'
import { useReleaseNow } from '@/features/context/api'
import { releaseCard, releaseId, releaseSpots } from '@/features/context/chart/marks'
import { releaseMarks } from '@/features/context/chart/releaseMarks'
import { ReleasePrimitive } from '@/features/context/chart/ReleasePrimitive'
import { nextPerEvent, RELEASE_NAMES, releaseTime } from '@/features/context/releases'

function ReleaseOverlay() {
  const { controller } = useChart()
  const { data, now } = useReleaseNow()
  const primitive = useSeriesPrimitive(
    useMemo(
      () =>
        new ReleasePrimitive({
          timeToLogical: (t) => controller.timeToLogical(t),
          logicalToX: (i) => controller.logicalToX(i),
        }),
      [controller],
    ),
  )
  const marks = useMemo(() => (data ? releaseMarks(data, now) : []), [data, now])
  useEffect(() => primitive.setMarks(marks), [primitive, marks])
  const spots = useMemo(
    () =>
      releaseSpots(marks, {
        x: (time) => {
          const logical = controller.timeToLogical(time)
          return logical === null ? null : controller.logicalToX(logical)
        },
        size: () => controller.chart.paneSize(0),
      }),
    [marks, controller],
  )
  useSpots('releases', spots)
  const source = useMemo<MarkSource>(
    () => ({
      group: 'Other',
      card: (id) => releaseCard(marks, now, id),
      list: () => marks.map((mark) => ({ id: releaseId(mark), price: null })),
    }),
    [marks, now],
  )
  useMarks('releases', source)
  const next = data ? nextPerEvent(data, now)[0] : undefined
  useSummaryLine(
    'releases',
    next ? `Next release: ${RELEASE_NAMES[next.event]}, ${releaseTime(next, now)}.` : null,
  )
  return null
}

/**
 * The release marks, on every timeframe below 1w. Only the single live chart renders this, as with
 * plans.
 */
export function ReleaseLayer() {
  const { timeframe } = useChart()
  return timeframe === '1w' ? null : <ReleaseOverlay />
}
