import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'

/** The planner's reasons, in words; several reasons may share a text. */
const TEXT: Record<string, string> = {
  planned: 'Became a plan',
  confidence: 'Share of the ranking below the minimum',
  opposing: 'The next longer candles point the other way',
  reward_to_risk: 'First target too close for the risk',
  same_trade: 'Already had a plan for the same trade',
  no_targets: 'No target beyond the entry',
  stop_invalid: 'No valid stop',
  stop_side: 'No valid stop',
  no_basis: 'No price for the perpetual at that moment',
  // Sizing's codes (planner/sizing.py, `SizingErrorCode`).
  invalid_input: 'Could not be sized',
  stop_wrong_side: 'Could not be sized',
  liquidation_infeasible: 'Could not be sized',
  below_min_order: 'Could not be sized',
  no_equity: 'No account equity to size it with',
}
const OTHER = 'Another reason'

/** Added up by text, the most frequent first, the plans always on top. */
function rows(setups: Record<string, number>): [text: string, count: number][] {
  const totals = new Map<string, number>()
  for (const [reason, n] of Object.entries(setups)) {
    const text = TEXT[reason] ?? OTHER
    totals.set(text, (totals.get(text) ?? 0) + n)
  }
  const top = (text: string) => (text === TEXT.planned ? 1 : 0)
  return [...totals].sort(([a, m], [b, n]) => top(b) - top(a) || n - m)
}

export function SetupOutcomes({ setups }: { setups?: Record<string, number> | null }) {
  if (!setups || Object.keys(setups).length === 0) return null
  return (
    <section aria-labelledby="setups-heading" className="flex flex-col gap-2">
      <h2 id="setups-heading" className="text-base font-medium">
        What became of the setups
      </h2>
      <p className="text-sm text-muted-foreground">
        A setup is a trade that a wave count offered. Each is counted once, by how it ended, in the
        period in which it was first seen. At the start and end of a run, “Became a plan” can
        therefore differ from the number of plans.
      </p>
      <div className="max-w-[480px]">
        <Table>
          <caption className="sr-only">Setups by what became of them</caption>
          <TableHeader>
            <TableRow>
              <TableHead scope="col">What happened</TableHead>
              <TableHead scope="col" className="text-right">
                Setups
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows(setups).map(([text, n]) => (
              <TableRow key={text}>
                <TableHead scope="row" className="font-normal whitespace-normal">
                  {text}
                </TableHead>
                <TableCell className="price text-right">{n.toLocaleString('en-US')}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  )
}
