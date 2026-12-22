import { useRouteError } from 'react-router'

import { ErrorState } from '@/components/ErrorState'

/**
 * Shown by the router when a screen throws while rendering (or its code fails to load). It
 * replaces only that screen, inside the app shell, and offers a reload.
 */
export function RouteError() {
  const error = useRouteError()
  return (
    <ErrorState
      title="This screen hit a problem"
      error={error}
      onRetry={() => window.location.reload()}
    />
  )
}
