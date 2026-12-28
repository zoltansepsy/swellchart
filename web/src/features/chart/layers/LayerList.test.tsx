import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { LayerList } from '@/features/chart/layers/LayerList'
import { LayersMenu } from '@/features/chart/layers/LayersMenu'
import { useUi } from '@/stores/ui'
import { seedAccount } from '@/test/accountFixtures'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'

beforeEach(resetStores)

const list = () =>
  render(
    <Providers>
      <LayerList />
    </Providers>,
  )

describe('LayerList', () => {
  it('has a row for the position only with a connected account', async () => {
    const { unmount } = list()
    expect(await screen.findByRole('switch', { name: 'CME gaps' })).toBeChecked()
    expect(screen.queryByRole('switch', { name: 'Your position' })).toBeNull()
    unmount()
    render(
      <Providers seed={(c) => seedAccount(c)}>
        <LayerList />
      </Providers>,
    )
    await userEvent.click(await screen.findByRole('switch', { name: 'Your position' }))
    expect(useUi.getState().showPositions).toBe(false)
  })

  it('switches a layer from anywhere on its row, and says what it is', async () => {
    list()
    const roadMap = screen.getByRole('switch', { name: 'Road map' })
    await screen.findByText(/Your own idea of the next months/)
    expect(roadMap).toHaveAccessibleDescription(/Your own idea/)
    await userEvent.click(screen.getByText('Road map'))
    await userEvent.click(screen.getByRole('switch', { name: 'Log scale' }))
    expect(useUi.getState()).toMatchObject({ showRoadMap: false, logScale: true })
  })

  it('counts the layers that are on in the button', async () => {
    useUi.setState({ pivotSensitivity: 'off' })
    render(
      <Providers>
        <LayersMenu />
      </Providers>,
    )
    const button = screen.getByRole('button', { name: /^Layers 7 on/ })
    await userEvent.click(button)
    await userEvent.click(await screen.findByRole('switch', { name: 'News' }))
    expect(button).toHaveTextContent('6 on')
  })
})
