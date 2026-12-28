import { lazy, Suspense } from 'react'

import { CardSkeleton, ListSkeleton, TableSkeleton } from '@/components/Skeletons'

// The layer list, the gap ledger, the gap inspector, the plan list, the context card and the news
// load with their first use, so they stay out of the main bundle. Each brings its own Suspense, so
// the shell's surfaces need no change.

const LazyLedger = lazy(() =>
  import('@/features/gaps/GapLedgerPanel').then((m) => ({ default: m.GapLedgerPanel })),
)

export function GapLedgerTab() {
  return (
    <Suspense fallback={<TableSkeleton label="gap ledger" />}>
      <LazyLedger />
    </Suspense>
  )
}

const LazyDetails = lazy(() =>
  import('@/features/gaps/GapDetails').then((m) => ({ default: m.GapDetails })),
)

export function GapDetailsView({ id }: { id: string }) {
  return (
    <Suspense fallback={<CardSkeleton label="gap" />}>
      <LazyDetails id={id} />
    </Suspense>
  )
}

const LazyPlanList = lazy(() =>
  import('@/features/plans/PlanListPanel').then((m) => ({ default: m.PlanListPanel })),
)

export function PlanListTab() {
  return (
    <Suspense fallback={<TableSkeleton label="trade plans" />}>
      <LazyPlanList />
    </Suspense>
  )
}

const LazyContext = lazy(() =>
  import('@/features/context/ContextCard').then((m) => ({ default: m.ContextCard })),
)

export function ContextSection() {
  return (
    <Suspense fallback={<CardSkeleton label="context" />}>
      <LazyContext />
    </Suspense>
  )
}

const LazyNews = lazy(() =>
  import('@/features/news/NewsPanel').then((m) => ({ default: m.NewsPanel })),
)

export function NewsTab() {
  return (
    <Suspense fallback={<ListSkeleton label="news" />}>
      <LazyNews />
    </Suspense>
  )
}

const LazyLayers = lazy(() =>
  import('@/features/chart/layers/LayerList').then((m) => ({ default: m.LayerList })),
)

export function LayerSection() {
  return (
    <Suspense fallback={<ListSkeleton label="layers" />}>
      <LazyLayers />
    </Suspense>
  )
}
