import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { CellHead } from '@/features/mtf/CellHead'
import type { LiveStatus } from '@/features/prices/useLiveCandles'

const head = (stream: LiveStatus) =>
  render(
    <CellHead
      tf="1h"
      main={false}
      counts={null}
      replayTime={null}
      reading={() => {}}
      older={null}
      stream={stream}
    />,
  )

describe('CellHead', () => {
  it.each([
    ['reconnecting', /^Reconnecting/],
    ['connecting', /^Connecting/],
    ['paused', /^Paused/],
  ] as const)('says that its own stream is %s', (stream, words) => {
    head(stream)
    expect(screen.getByText(words)).toBeInTheDocument()
  })

  it.each(['live', 'unavailable'] as const)('says nothing of a %s stream', (stream) => {
    head(stream)
    expect(screen.queryByText(/connecting|paused/i)).toBeNull()
  })
})
