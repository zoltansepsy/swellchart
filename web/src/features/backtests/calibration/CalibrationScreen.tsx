import { ArrowLeft } from 'lucide-react'
import { Link, Navigate, useParams } from 'react-router'

import { CardSkeleton } from '@/components/Skeletons'
import { ErrorState } from '@/components/ErrorState'
import { useMe } from '@/features/auth/me'
import { FitList } from '@/features/backtests/calibration/FitList'
import { FitView } from '@/features/backtests/calibration/FitView'
import { History } from '@/features/backtests/calibration/History'
import { InForce } from '@/features/backtests/calibration/InForce'

/** Admins only: what is in force, the fits, and applying or undoing them. */
export function CalibrationScreen() {
  const me = useMe()
  const { fitId } = useParams()
  const id =
    fitId && /^\d+$/.test(fitId) && Number.isSafeInteger(Number(fitId)) ? Number(fitId) : null

  if (!me.data) {
    return me.isError ? (
      <ErrorState error={me.error} onRetry={() => void me.refetch()} />
    ) : (
      <div className="p-4">
        <CardSkeleton label="calibration" />
      </div>
    )
  }
  if (me.data.role !== 'admin') return <Navigate to="/backtests" replace />

  return (
    <div className="@container mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      {fitId !== undefined ? (
        <FitView id={id} />
      ) : (
        <>
          <Link
            to="/backtests"
            className="inline-flex items-center gap-1 self-start rounded-sm text-sm underline underline-offset-3 outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <ArrowLeft className="size-4" aria-hidden />
            All backtests
          </Link>
          <header>
            <h1 className="text-xl font-semibold">Calibration</h1>
            <p className="text-sm text-muted-foreground">
              Shows, beside the share of the ranking, how often past counts and plans with a similar
              share reached target 1 first. Applies to every member.
            </p>
          </header>
          <InForce />
          <FitList />
          <History />
        </>
      )}
    </div>
  )
}
