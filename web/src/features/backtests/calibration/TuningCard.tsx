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
import { WeightsTable } from '@/features/backtests/calibration/WeightsTable'
import { rText } from '@/lib/backtests'
import type { PlanEffect, Tuning } from '@/lib/calibration'

const PERIOD: Record<PlanEffect['period'], string> = {
  train: '2018–22',
  validation: '2023–24',
  test: '2025 on',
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
                    <TableHead scope="col">Plans made</TableHead>
                    <TableHead scope="col" className="text-right">
                      Before
                    </TableHead>
                    <TableHead scope="col" className="text-right">
                      After
                    </TableHead>
                    <TableHead scope="col" className="text-right">
                      R before
                    </TableHead>
                    <TableHead scope="col" className="text-right">
                      R after
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {tuning.plan_effect.map((e) => (
                    <TableRow key={e.period}>
                      <TableHead scope="row" className="font-normal">
                        {PERIOD[e.period]}
                      </TableHead>
                      <TableCell className="price text-right">{e.plans_before}</TableCell>
                      <TableCell className="price text-right">{e.plans_after}</TableCell>
                      <TableCell className="price text-right">
                        {rText(e.expectancy_before)}
                      </TableCell>
                      <TableCell className="price text-right">
                        {rText(e.expectancy_after)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <p className="text-xs text-muted-foreground">
                R is per plan made. Only plans the new weights would drop are taken out. Plans they
                would add are unknown.
              </p>
            </>
          )}
        </>
      )}
    </section>
  )
}
