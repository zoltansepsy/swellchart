import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ReplayBar, ReplayBarView } from '@/features/mtf/replay/ReplayBar'
import { useReplay } from '@/features/mtf/replay/replayStore'

const HOUR = 3600
const domain = Array.from({ length: 10 }, (_, i) => Date.UTC(2026, 11, 21, 6 + i) / 1000 + 0 * HOUR)

beforeEach(() => {
  useReplay.getState().start('BTC', 1)
  useReplay.getState().setTime(domain[3]!)
})
afterEach(() => {
  useReplay.getState().exit()
  vi.useRealTimers()
})

describe('ReplayBar', () => {
  it('steps back and forward to the neighbouring bar closes', async () => {
    render(<ReplayBar domain={domain} stepTf="1h" prefetch={vi.fn()} />)
    await userEvent.click(screen.getByRole('button', { name: 'Next 1h bar' }))
    expect(useReplay.getState().time).toBe(domain[4])
    await userEvent.click(screen.getByRole('button', { name: 'Previous 1h bar' }))
    await userEvent.click(screen.getByRole('button', { name: 'Previous 1h bar' }))
    expect(useReplay.getState().time).toBe(domain[2])
  })

  it('has a slider named for the time, with the time in words', () => {
    render(<ReplayBar domain={domain} stepTf="1h" prefetch={vi.fn()} />)
    const slider = screen.getByRole('slider', { name: 'Replay time' })
    expect(slider).toHaveAttribute('aria-valuetext', 'Mon 21 Dec 2026 09:00 UTC')
    expect(slider).toHaveValue('3')
  })

  it('jumps to the point the slider is moved to', () => {
    render(<ReplayBar domain={domain} stepTf="1h" prefetch={vi.fn()} />)
    const slider = screen.getByRole('slider', { name: 'Replay time' })
    act(() => {
      // A range input's value is set through its native setter so React sees the change.
      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      set.call(slider, '7')
      slider.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(useReplay.getState().time).toBe(domain[7])
  })

  it('plays one step per second at 1× and four at 4×, and stops at the end', () => {
    vi.useFakeTimers()
    const prefetch = vi.fn()
    render(<ReplayBar domain={domain} stepTf="1h" prefetch={prefetch} />)
    act(() => useReplay.getState().setPlaying(true))
    act(() => void vi.advanceTimersByTime(2000))
    expect(useReplay.getState().time).toBe(domain[5])
    expect(prefetch).toHaveBeenCalledWith(domain[6])
    act(() => useReplay.getState().setSpeed(4))
    act(() => void vi.advanceTimersByTime(1000))
    expect(useReplay.getState().time).toBe(domain[9])
    act(() => void vi.advanceTimersByTime(1000))
    expect(useReplay.getState().playing).toBe(false)
    expect(useReplay.getState().time).toBe(domain[9])
  })

  it('exits replay', async () => {
    render(<ReplayBar domain={domain} stepTf="1h" prefetch={vi.fn()} />)
    await userEvent.click(screen.getByRole('button', { name: /exit replay/i }))
    expect(useReplay.getState().instrument).toBeNull()
  })

  it('announces the time after a step, and not while playing', async () => {
    render(<ReplayBar domain={domain} stepTf="1h" prefetch={vi.fn()} />)
    const live = document.querySelector('[aria-live="polite"]')!
    await userEvent.click(screen.getByRole('button', { name: 'Next 1h bar' }))
    expect(live).toHaveTextContent('Replay at Mon 21 Dec 2026 10:00 UTC.')
    act(() => useReplay.getState().setPlaying(true))
    expect(live).toBeEmptyDOMElement()
  })
})

describe('ReplayBarView', () => {
  const base = {
    domain,
    time: domain[0]!,
    stepTf: '1h' as const,
    playing: false,
    speed: 1 as const,
    onTime: vi.fn(),
    onPlaying: vi.fn(),
    onSpeed: vi.fn(),
    onExit: vi.fn(),
  }
  it('cannot step back at the start or forward at the end', () => {
    const { rerender } = render(<ReplayBarView {...base} />)
    expect(screen.getByRole('button', { name: 'Previous 1h bar' })).toBeDisabled()
    rerender(<ReplayBarView {...base} time={domain[9]!} />)
    expect(screen.getByRole('button', { name: 'Next 1h bar' })).toBeDisabled()
  })
  it('says what it steps and which part of the screen stays live', () => {
    render(<ReplayBarView {...base} note="The selected count is not stored at this time." />)
    expect(screen.getByRole('region', { name: 'Replay' })).toHaveTextContent(
      'Steps: 1h bars. The selected count is not stored at this time. Panels and lists stay live; only the chart replays.',
    )
  })
})
