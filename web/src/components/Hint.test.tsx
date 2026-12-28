import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { CLOSE_DELAY, Hint, OPEN_DELAY } from '@/components/Hint'
import { useHelp } from '@/features/help/helpStore'
import { loadTermTexts } from '@/features/help/loadTermTexts'
import { TERM_TEXTS } from '@/features/help/termTexts'
import { setViewport } from '@/test/media'

const HINT = TERM_TEXTS.stop.hint

const show = (onRow?: () => void) =>
  render(
    <div onClick={onRow} onKeyDown={onRow}>
      <Hint term="stop" live="Level 94,950.0 · ↓ 2.1%">
        Stop
      </Hint>
      <button type="button">Next</button>
    </div>,
  )
const what = () => screen.getByRole('button', { name: 'What is Stop?' })
const card = () => screen.queryByRole('dialog', { name: 'Stop' })
const mouse = { pointerType: 'mouse' }
const wait = (ms: number) => act(() => vi.advanceTimersByTime(ms))

beforeEach(() => loadTermTexts())
afterEach(() => {
  vi.useRealTimers()
  useHelp.setState({ opener: null })
})

describe('Hint with a mouse', () => {
  beforeEach(() => vi.useFakeTimers())

  it('opens after the pointer rests, and closes after it left label and card', () => {
    show()
    fireEvent.pointerEnter(what().parentElement!, mouse)
    wait(OPEN_DELAY - 1)
    expect(card()).toBeNull()
    wait(1)
    expect(card()).toHaveTextContent(HINT)
    expect(what()).toHaveAttribute('aria-expanded', 'true')
    expect(what()).toHaveAttribute('aria-controls', card()!.id)

    // Into the card: it stays.
    fireEvent.pointerLeave(what().parentElement!, mouse)
    fireEvent.pointerEnter(card()!, mouse)
    wait(CLOSE_DELAY)
    expect(card()).not.toBeNull()

    fireEvent.pointerLeave(card()!, mouse)
    wait(CLOSE_DELAY)
    expect(card()).toBeNull()
  })

  it('does not open for a pointer that passes, or while a button is held', () => {
    show()
    const wrap = what().parentElement!
    fireEvent.pointerEnter(wrap, mouse)
    fireEvent.pointerLeave(wrap, mouse)
    wait(OPEN_DELAY)
    fireEvent.pointerEnter(wrap, { ...mouse, buttons: 1 })
    wait(OPEN_DELAY)
    expect(card()).toBeNull()
  })

  it('stays after a click when the pointer leaves', () => {
    show()
    fireEvent.pointerEnter(what().parentElement!, mouse)
    wait(OPEN_DELAY)
    fireEvent.click(what(), { detail: 1 })
    fireEvent.pointerLeave(what().parentElement!, mouse)
    wait(CLOSE_DELAY)
    expect(card()).not.toBeNull()
  })
})

describe('Hint pinned', () => {
  it('closes at a press elsewhere, and at Esc', async () => {
    const user = userEvent.setup()
    show()
    await user.click(what())
    expect(card()).not.toBeNull()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(card()).toBeNull()
    await user.click(what())
    await user.keyboard('{Escape}')
    expect(card()).toBeNull()
  })
})

describe('Hint with the keyboard', () => {
  it('does not open on focus alone', async () => {
    const user = userEvent.setup()
    show()
    await user.tab()
    expect(what()).toHaveFocus()
    expect(card()).toBeNull()
  })

  it.each(['{Enter}', ' '])('opens with %j, and Esc gives the focus back', async (key) => {
    const user = userEvent.setup()
    useHelp.setState({ opener: vi.fn() })
    show()
    await user.tab()
    await user.keyboard(key)
    expect(screen.getByRole('button', { name: 'More in Help →' })).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(card()).toBeNull()
    expect(what()).toHaveFocus()
  })

  it('moves the focus into the card when there is no link, and Tab goes on from the ?', async () => {
    const user = userEvent.setup()
    show()
    await user.tab()
    await user.keyboard('{Enter}')
    expect(card()).toHaveFocus()
    await user.tab()
    expect(card()).toBeNull()
    expect(screen.getByRole('button', { name: 'Next' })).toHaveFocus()
  })

  it('opens the help panel at the term', async () => {
    const user = userEvent.setup()
    const opener = vi.fn()
    useHelp.setState({ opener })
    show()
    await user.click(what())
    await user.click(screen.getByRole('button', { name: 'More in Help →' }))
    expect(opener).toHaveBeenCalledWith('stop', expect.any(HTMLButtonElement))
    expect(card()).toBeNull()
  })
})

describe('Two hints', () => {
  it('closes a pinned card when another opens by hover', () => {
    vi.useFakeTimers()
    render(
      <>
        <Hint term="stop">Stop</Hint>
        <Hint term="entry">Entry</Hint>
      </>,
    )
    fireEvent.click(what(), { detail: 1 })
    expect(card()).not.toBeNull()
    const other = screen.getByRole('button', { name: 'What is Entry?' })
    fireEvent.pointerEnter(other.parentElement!, mouse)
    wait(OPEN_DELAY)
    expect(screen.getByRole('dialog', { name: 'Entry' })).toBeInTheDocument()
    expect(card()).toBeNull()
  })
})

describe('Hint and the row that holds it', () => {
  it.each(['{Enter}', ' '])('is not pressed by %j on the ?', async (key) => {
    const user = userEvent.setup()
    const onRow = vi.fn()
    show(onRow)
    await user.tab()
    onRow.mockClear()
    await user.keyboard(key)
    expect(card()).not.toBeNull()
    expect(onRow).not.toHaveBeenCalled()
  })
})

describe('Hint by touch', () => {
  const touch = (element: Element) =>
    userEvent.setup().pointer({ keys: '[TouchA]', target: element })

  it('opens a card on a tablet, closed by a second tap, without a press on the row', async () => {
    const onRow = vi.fn()
    show(onRow)
    await touch(what())
    expect(card()).toHaveTextContent(HINT)
    await touch(what())
    expect(card()).toBeNull()
    expect(onRow).not.toHaveBeenCalled()
  })

  it.each(['the × button', 'the dimmed page'])(
    'closes a phone sheet with %s, without a press on the row',
    async (way) => {
      setViewport({ width: 390 })
      const onRow = vi.fn()
      show(onRow)
      await touch(what())
      expect(screen.getByRole('dialog', { name: 'Stop' })).toBeInTheDocument()
      await touch(
        way === 'the × button'
          ? screen.getByRole('button', { name: 'Close' })
          : document.querySelector('[data-state="open"].fixed.inset-0')!,
      )
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
      expect(onRow).not.toHaveBeenCalled()
    },
  )

  it('opens a sheet on a phone, with the value in words', async () => {
    setViewport({ width: 390 })
    show()
    await touch(what())
    const sheet = screen.getByRole('dialog', { name: 'Stop' })
    expect(sheet).toHaveAttribute('data-bottom-sheet')
    expect(sheet).toHaveTextContent(HINT)
    expect(sheet).toHaveTextContent('Level 94,950.0 · down 2.1%')
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})
