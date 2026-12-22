import { create } from 'zustand'
import { persist } from 'zustand/middleware'

import {
  DEFAULT_LEDGER,
  DEFAULT_SORT,
  type LedgerColumn,
  type LedgerFilters,
  type LedgerSort,
} from '@/features/gaps/ledger/model'

interface LedgerState extends LedgerFilters {
  sort: LedgerSort
  setFilters: (patch: Partial<LedgerFilters>) => void
  /** The same column flips direction; a new column starts descending for date, fill and age. */
  setSort: (column: LedgerColumn) => void
  setSortDir: (dir: LedgerSort['dir']) => void
  reset: () => void
}

const DESC_FIRST: readonly LedgerColumn[] = ['date', 'fill', 'age']

/**
 * The ledger's filters and sort, kept in the browser and shared by the Gaps screen and the
 * drawer. A UI preference, not user data, so signing out leaves it alone.
 */
export const useLedger = create<LedgerState>()(
  persist(
    (set) => ({
      ...DEFAULT_LEDGER,
      sort: DEFAULT_SORT,
      setFilters: (patch) =>
        set((s) => ({
          ...patch,
          // A different kind has different markets.
          ...(patch.kind !== undefined && patch.kind !== s.kind && patch.market === undefined
            ? { market: 'all' }
            : {}),
        })),
      setSort: (column) =>
        set((s) => ({
          sort:
            s.sort.column === column
              ? { column, dir: s.sort.dir === 'asc' ? 'desc' : 'asc' }
              : { column, dir: DESC_FIRST.includes(column) ? 'desc' : 'asc' },
        })),
      setSortDir: (dir) => set((s) => ({ sort: { ...s.sort, dir } })),
      reset: () => set({ ...DEFAULT_LEDGER }),
    }),
    {
      name: 'swellchart-gap-ledger',
      // `minor` is a per-session override of the Settings switch, so it is not kept.
      partialize: ({ kind, market, status, fvgTf, sort }) => ({
        kind,
        market,
        status,
        fvgTf,
        sort,
      }),
    },
  ),
)
