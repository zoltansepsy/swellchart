import { TriangleAlert } from 'lucide-react'

import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { brierText, weightsVerdict } from '@/features/backtests/calibration/texts'
import { TIMES_RISK } from '@/features/backtests/words'
import { WeightsTable } from '@/features/backtests/calibration/WeightsTable'
import { rText } from '@/lib/backtests'
import type { PlanEffect, Tuning } from '@/lib/calibration'

const PERIOD: Record<PlanEffect['period'], string> = {
  train: 'Years 2018–22',
  validation: 'Years 2023–24',
  test: 'Years from 2025',
}

export function WorseWarning({ children }: { children: string }) {
  return (
    <p className="flex gap-2 text-sm">
      <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
      <span>{children}</span>
    </p>
  )
}

export function TuningCard({ tuning }: { tuning: Tuning }) {
  const verdict = weightsVerdict(tuning)
  const brier = brierText(
    tuning.test_brier_tuned,
    tuning.test_brier_run,
    tuning.difference,
    tuning.low,
    tuning.high,
  )
  return (
    <section
      aria-label="Tuned weights"
      className="flex flex-col gap-3 rounded-lg border bg-card p-3"
    >
      <h2 className="text-base font-medium">Tuned weights</h2>
      <p className="text-sm">{tuning.detail}</p>
      {tuning.status === 'tuned' && tuning.weights_tuned && (
        <>
          <WeightsTable
            from={tuning.weights_run}
            to={tuning.weights_tuned}
            fromLabel="In the run"
            toLabel="Tuned"
          />
          {verdict &&
            (tuning.verdict === 'worse' ? (
              <WorseWarning>{verdict}</WorseWarning>
            ) : (
              <p className="text-sm">{verdict}</p>
            ))}
          {brier && <p className="text-xs text-muted-foreground">{brier}</p>}
          {tuning.plan_effect.length > 0 && (
            <>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead scope="col">Period</TableHead>
                    <TableHead scope="col" className="px-1.5 text-right whitespace-normal">
                      Plans before
                    </TableHead>
                    <TableHead scope="col" className="px-1.5 text-right whitespace-normal">
                      Plans after
                    </TableHead>
                    <TableHead scope="col" className="px-1.5 text-right whitespace-normal">
                      Result before
                    </TableHead>
                    <TableHead scope="col" className="px-1.5 text-right whitespace-normal">
                      Result after
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {tuning.plan_effect.map((e) => (
                    <TableRow key={e.period}>
                      <TableHead scope="row" className="font-normal whitespace-normal">
                        {PERIOD[e.period]}
                      </TableHead>
                      <TableCell className="price px-1.5 text-right">{e.plans_before}</TableCell>
                      <TableCell className="price px-1.5 text-right">{e.plans_after}</TableCell>
                      <TableCell className="price px-1.5 text-right">
                        {rText(e.expectancy_before)}
                      </TableCell>
                      <TableCell className="price px-1.5 text-right">
                        {rText(e.expectancy_after)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <p className="text-xs text-muted-foreground">
                Result: per plan made, in times the risk ({TIMES_RISK}). Only plans the new weights
                would drop are taken out. Plans they would add are unknown.
              </p>
            </>
          )}
        </>
      )}
    </section>
  )
}
