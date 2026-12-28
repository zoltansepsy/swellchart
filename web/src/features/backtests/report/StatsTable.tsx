import { ChevronDown, ChevronRight } from 'lucide-react'
import { Fragment, useState, type ReactNode } from 'react'

import { useLayout } from '@/app/layout'
import { Hint } from '@/components/Hint'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import type { TermKey } from '@/features/help/terms'

export interface Column<T> {
  key: string
  header: string
  /** The head in the table, where room is short; `header` is then read out and on the cards. */
  short?: string
  /** For a head that is a special word: adds its hint. */
  term?: TermKey
  cell: (data: T) => ReactNode
}

export interface Row<T> {
  id: string
  label: string
  data: T
  /** Shown behind a disclosure. */
  children?: Row<T>[]
}

interface StatsTableProps<T> {
  caption: string
  columns: Column<T>[]
  rows: Row<T>[]
  /** What the rows are grouped by: the head of the first column. */
  head: string
}

function Head({ term, header, short }: { term?: TermKey; header: string; short?: string }) {
  const shown = short ? (
    <>
      <span aria-hidden>{short}</span>
      <span className="sr-only">{header}</span>
    </>
  ) : (
    header
  )
  if (!term) return shown
  return (
    <Hint term={term} name={header} flow>
      {shown}
    </Hint>
  )
}

function Disclosure({
  label,
  open,
  onToggle,
}: {
  label: string
  open: boolean
  onToggle: () => void
}) {
  const Icon = open ? ChevronDown : ChevronRight
  return (
    <button
      type="button"
      aria-expanded={open}
      onClick={onToggle}
      className="flex min-w-20 items-center lg:min-w-32 gap-1 rounded-sm text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
      {label}
    </button>
  )
}

function Card<T>({ row, columns }: { row: Row<T>; columns: Column<T>[] }) {
  return (
    <dl className="grid grid-cols-2 gap-x-3 gap-y-2">
      {columns.map((c) => (
        <div key={c.key}>
          <dt className="relative text-xs text-muted-foreground">
            <Head term={c.term} header={c.header} />
          </dt>
          <dd className="price text-sm">{c.cell(row.data)}</dd>
        </div>
      ))}
    </dl>
  )
}

/** Groups of a report: a table with the group held in place, or one card each on the phone. */
export function StatsTable<T>({ caption, columns, rows, head }: StatsTableProps<T>) {
  const phone = useLayout().mode === 'phone'
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set())
  const toggle = (id: string) =>
    setOpen((current) => {
      const next = new Set(current)
      if (!next.delete(id)) next.add(id)
      return next
    })

  if (phone) {
    return (
      <ul aria-label={caption} className="flex flex-col gap-2">
        {rows.map((row) => (
          <li key={row.id} className="flex flex-col gap-2 rounded-lg border bg-card p-3">
            <h3 className="text-sm font-medium">{row.label}</h3>
            <Card row={row} columns={columns} />
            {row.children?.length ? (
              <>
                <div className="text-sm">
                  <Disclosure
                    label={`${row.label} by share of the ranking`}
                    open={open.has(row.id)}
                    onToggle={() => toggle(row.id)}
                  />
                </div>
                {open.has(row.id) &&
                  row.children.map((child) => (
                    <div key={child.id} className="flex flex-col gap-2 border-t pt-2">
                      <h4 className="text-sm">{child.label}</h4>
                      <Card row={child} columns={columns} />
                    </div>
                  ))}
              </>
            ) : null}
          </li>
        ))}
      </ul>
    )
  }

  const cells = (row: Row<T>) =>
    columns.map((c) => (
      <TableCell key={c.key} className="price px-1 text-right align-top last:pr-2">
        {c.cell(row.data)}
      </TableCell>
    ))
  return (
    <Table>
      <caption className="sr-only">{caption}</caption>
      <TableHeader>
        <TableRow>
          <TableHead scope="col" className="sticky left-0 bg-background">
            {head}
          </TableHead>
          {columns.map((c) => (
            <TableHead
              key={c.key}
              scope="col"
              className="relative px-1 text-right whitespace-normal last:pr-2"
            >
              <Head term={c.term} header={c.header} short={c.short} />
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <Fragment key={row.id}>
            <TableRow>
              <TableHead
                scope="row"
                className="sticky left-0 bg-background align-top font-normal whitespace-normal"
              >
                {row.children?.length ? (
                  <Disclosure
                    label={row.label}
                    open={open.has(row.id)}
                    onToggle={() => toggle(row.id)}
                  />
                ) : (
                  row.label
                )}
              </TableHead>
              {cells(row)}
            </TableRow>
            {open.has(row.id) &&
              row.children?.map((child) => (
                <TableRow key={child.id} className="text-muted-foreground">
                  <TableHead
                    scope="row"
                    className="sticky left-0 bg-background pl-7 align-top font-normal whitespace-normal text-muted-foreground"
                  >
                    <span className="sr-only">{row.label}, </span>
                    {child.label}
                  </TableHead>
                  {cells(child)}
                </TableRow>
              ))}
          </Fragment>
        ))}
      </TableBody>
    </Table>
  )
}
