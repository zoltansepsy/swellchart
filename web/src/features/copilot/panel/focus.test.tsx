import { waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { renderCopilot } from '@/test/CopilotHarness'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { useCopilot } from '@/stores/copilot'

beforeEach(() => {
  resetStores()
  document.body.replaceChildren()
  fakeApi({})
})

/** The focus was asked for by a button; by the time the panel is there it may be elsewhere. */
describe('the composer on a slow first load', () => {
  function ask() {
    const opener = document.body.appendChild(document.createElement('button'))
    const elsewhere = document.body.appendChild(document.createElement('input'))
    opener.focus()
    useCopilot.getState().requestFocus()
    return { opener, elsewhere }
  }
  const field = (find: (name: string) => HTMLElement | null) =>
    find('Question for the copilot') as HTMLElement

  it('takes focus from the button that asked', async () => {
    ask()
    const { getByRole } = await renderCopilot({ seed: { conversations: [] } })
    // The focus is taken in an effect, which can run after the panel's text is on screen.
    await waitFor(() => expect(field((name) => getByRole('textbox', { name }))).toHaveFocus())
  })

  it('leaves it in a field the member went to meanwhile', async () => {
    const { elsewhere } = ask()
    elsewhere.focus()
    await renderCopilot({ seed: { conversations: [] } })
    expect(elsewhere).toHaveFocus()
    expect(useCopilot.getState().wantFocus).toBe(false)
  })
})
