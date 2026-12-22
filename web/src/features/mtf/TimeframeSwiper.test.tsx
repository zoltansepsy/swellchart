import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { TimeframeSwiper } from '@/features/mtf/TimeframeSwiper'
import { resetStores } from '@/test/fixtures'
import { MTF_INSTRUMENT, seedMtf } from '@/test/mtfFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'

beforeEach(() => {
  resetStores()
  useUi.setState({ instrument: MTF_INSTRUMENT, timeframe: '1h', layoutMode: 'phone' })
})

function mount(conflicts: 0 | 1 = 1) {
  return render(
    <Providers seed={(c) => seedMtf(c, { timeframe: null, conflicts })}>
      <TimeframeSwiper instrument={MTF_INSTRUMENT} />
    </Providers>,
  )
}

const swipe = (el: HTMLElement, from: number, to: number) => {
  fireEvent.pointerDown(el, { clientX: from, clientY: 100, timeStamp: 0 })
  fireEvent.pointerUp(el, { clientX: to, clientY: 102, timeStamp: 300 })
}

describe('TimeframeSwiper', () => {
  it('is a radio group of the five timeframes with the current one checked', async () => {
    mount()
    const group = await screen.findByRole('radiogroup', { name: 'Timeframe' })
    const radios = screen.getAllByRole('radio')
    expect(radios).toHaveLength(5)
    expect(group).toContainElement(radios[0]!)
    expect(radios.filter((r) => r.getAttribute('aria-checked') === 'true')).toHaveLength(1)
    expect(screen.getByRole('radio', { name: /^1h/, checked: true })).toBeInTheDocument()
  })

  it('names the next move and the conflict in each timeframe', async () => {
    mount()
    expect(
      await screen.findByRole('radio', { name: /^4h, next move (up|down), conflicts with 1h/ }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('radio', { name: /^1h, next move (up|down), conflicts with 4h/ }),
    ).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /^1w, next move/ })).not.toHaveAccessibleName(
      /conflicts/,
    )
  })

  it('moves with the arrow keys, Home and End', async () => {
    mount()
    const checked = await screen.findByRole('radio', { name: /^1h/ })
    checked.focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(useUi.getState().timeframe).toBe('4h')
    await userEvent.keyboard('{Home}')
    expect(useUi.getState().timeframe).toBe('15m')
    await userEvent.keyboard('{End}')
    expect(useUi.getState().timeframe).toBe('1w')
    await userEvent.keyboard('{ArrowRight}')
    expect(useUi.getState().timeframe).toBe('1w')
  })

  it('selects a tapped timeframe', async () => {
    mount()
    await userEvent.click(await screen.findByRole('radio', { name: /^1d/ }))
    expect(useUi.getState().timeframe).toBe('1d')
  })

  it('goes to the next higher timeframe on a swipe left, and the lower on a swipe right', async () => {
    mount()
    const group = await screen.findByRole('radiogroup')
    swipe(group, 300, 150)
    expect(useUi.getState().timeframe).toBe('4h')
    swipe(group, 100, 250)
    expect(useUi.getState().timeframe).toBe('1h')
  })

  it('does not wrap past the ends', async () => {
    useUi.setState({ timeframe: '1w' })
    mount()
    const group = await screen.findByRole('radiogroup')
    swipe(group, 300, 100)
    expect(useUi.getState().timeframe).toBe('1w')
  })
})
