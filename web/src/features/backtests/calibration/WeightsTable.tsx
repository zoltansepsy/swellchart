import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { weightChanges } from '@/features/backtests/calibration/texts'
import type { Weights } from '@/lib/calibration'

export function WeightsTable({
  from,
  to,
  fromLabel,
  toLabel,
}: {
  from: Weights
  to: Weights
  fromLabel: string
  toLabel: string
}) {
  const changes = weightChanges(from, to)
  if (!changes.length) return <p className="text-sm">No weight changes.</p>
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead scope="col">Guideline</TableHead>
          <TableHead scope="col" className="text-right">
            {fromLabel}
          </TableHead>
          <TableHead scope="col" className="text-right">
            {toLabel}
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {changes.map((c) => (
          <TableRow key={c.key}>
            <TableHead scope="row" className="font-normal whitespace-normal">
              {c.label}
            </TableHead>
            <TableCell className="price text-right">{c.from}</TableCell>
            <TableCell className="price text-right">{c.to}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
