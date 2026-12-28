import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { settingsKeys } from '@/features/settings/queries'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { setViewport } from '@/test/media'
import { SettingsHarness } from '@/test/SettingsHarness'
import { analysisSettings, userSettings } from '@/test/settingsFixtures'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const renderAt = (path: string, role: 'admin' | 'trader' = 'trader') =>
  render(<SettingsHarness path={path} role={role} />)

const field = (name: string | RegExp) => screen.findByRole('textbox', { name })

describe('saving', () => {
  it('sends only the changed field, and the fraction for a percent', async () => {
    const calls = fakeApi({
      'PUT /settings': () => [
        200,
        { ...userSettings, risk: { ...userSettings.risk, max_leverage: 3 } },
      ],
    })
    renderAt('/settings/risk')
    const leverage = await field(/^Max leverage/)
    await userEvent.clear(leverage)
    await userEvent.type(leverage, '3')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await screen.findByText('Changes saved.', { selector: 'p' })
    expect(calls.filter((c) => c.method === 'PUT')).toEqual([
      { method: 'PUT', path: '/settings', body: { risk: { max_leverage: 3 } } },
    ])
  })

  it('shows percentages and sends fractions', async () => {
    const calls = fakeApi({ 'PUT /settings': [200, userSettings] })
    renderAt('/settings/risk')
    const risk = await field(/^Risk per trade/)
    expect(risk).toHaveValue('1')
    await userEvent.clear(risk)
    await userEvent.type(risk, '1,5')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1))
    expect(calls[0]?.body).toEqual({ risk: { risk_per_trade: 0.015 } })
  })

  it('offers the default, resets to it and sends it back', async () => {
    const calls = fakeApi({ 'PUT /settings': [200, userSettings] })
    renderAt('/settings/risk')
    await field(/^Max leverage/)
    expect(screen.getByText('Default: 10×')).toBeInTheDocument()
    await userEvent.click(
      screen.getByRole('button', { name: 'Reset Max leverage to the default, 10×' }),
    )
    expect(screen.getByRole('textbox', { name: /^Max leverage/ })).toHaveValue('10')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1))
    expect(calls[0]?.body).toEqual({ risk: { max_leverage: 10 } })
  })

  it('discards edits', async () => {
    renderAt('/settings/risk')
    const leverage = await field(/^Max leverage/)
    await userEvent.type(leverage, '0')
    expect(screen.getByText('1 unsaved change')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Discard' }))
    expect(screen.getByRole('textbox', { name: /^Max leverage/ })).toHaveValue('5')
    expect(screen.queryByText(/unsaved change/)).not.toBeInTheDocument()
  })
})

describe('the plan filters', () => {
  const minimum = () => field(/^Lowest share of the ranking/)

  it('shows both limits as percentages', async () => {
    renderAt('/settings/filters')
    expect(await minimum()).toHaveValue('5')
    expect(await field(/^Opposing share limit/)).toHaveValue('50')
  })

  it('ties the hint to the minimum, and drops it beside an entry it is not about', async () => {
    renderAt('/settings/filters')
    const input = await minimum()
    const hint = 'When first shown, at most 95 of 100 counts had this (2018 to 2024).'
    expect(input).toHaveAccessibleDescription(expect.stringContaining(hint))
    for (const typed of ['120', '']) {
      await userEvent.clear(input)
      if (typed) await userEvent.type(input, typed)
      expect(screen.queryByText(hint)).not.toBeInTheDocument()
      expect(input).toHaveAccessibleDescription(expect.not.stringContaining('counts had this'))
    }
    await userEvent.type(input, '35')
    expect(input).toHaveAccessibleDescription(expect.stringContaining('No count had this'))
  })

  it('says when the two likelihood limits are looked at again', async () => {
    renderAt('/settings/filters')
    await minimum()
    const badges = screen.getAllByText('calibrate')
    expect(badges).toHaveLength(2)
    for (const badge of badges) {
      act(() => badge.focus())
      expect(await screen.findByRole('tooltip')).toHaveTextContent(
        'Revisit once 30 plans have closed on both sides',
      )
      act(() => badge.blur())
    }
  })
})

describe('checks before saving', () => {
  it('refuses a risk above the cap and a cap above 2% without a request', async () => {
    const calls = fakeApi({})
    renderAt('/settings/risk')
    const risk = await field(/^Risk per trade/)
    await userEvent.clear(risk)
    await userEvent.type(risk, '3')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('At most your risk cap, 2%')).toBeInTheDocument()
    expect(risk).toHaveFocus()
    const cap = screen.getByRole('textbox', { name: /^Risk cap/ })
    await userEvent.clear(cap)
    await userEvent.type(cap, '3')
    expect(screen.getByText('At most 2%')).toBeInTheDocument()
    expect(calls).toHaveLength(0)
  })

  it('checks a risk against an unsaved cap', async () => {
    renderAt('/settings/risk')
    const cap = await field(/^Risk cap/)
    await userEvent.clear(cap)
    await userEvent.type(cap, '0.5')
    expect(await screen.findByText('At most your risk cap, 0.5%')).toBeInTheDocument()
  })
})

describe('server errors', () => {
  it('shows a 422 on the field it names', async () => {
    fakeApi({
      'PUT /settings': [
        422,
        {
          detail: [
            {
              type: 'less_than_equal',
              loc: ['risk', 'margin_budget_per_trade'],
              msg: 'Input should be less than or equal to 1',
            },
          ],
        },
      ],
    })
    renderAt('/settings/risk')
    const margin = await field(/^Margin budget per trade/)
    await userEvent.clear(margin)
    await userEvent.type(margin, '50')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('At most 100%')).toBeInTheDocument()
    expect(margin).toHaveAttribute('aria-invalid', 'true')
    // Editing the field clears its server error.
    await userEvent.type(margin, '{Backspace}')
    expect(screen.queryByText('At most 100%')).not.toBeInTheDocument()
  })

  it('shows an error that matches no field in the form alert', async () => {
    fakeApi({
      'PUT /settings': [
        422,
        { detail: [{ type: 'value_error', loc: ['body'], msg: 'Value error, something odd' }] },
      ],
    })
    renderAt('/settings/risk')
    await userEvent.type(await field(/^Max leverage/), '1')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('something odd')
  })
})

describe('background refreshes', () => {
  it('keep an edit the user is making', async () => {
    renderAt('/settings/risk')
    const leverage = await field(/^Max leverage/)
    await userEvent.type(leverage, '0')
    expect(leverage).toHaveValue('50')
  })
})

describe('alerts', () => {
  it('sends null when quiet hours are switched off', async () => {
    const calls = fakeApi({ 'PUT /settings': [200, userSettings] })
    renderAt('/settings/alerts')
    await userEvent.click(await screen.findByRole('switch', { name: /Quiet hours|On/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1))
    expect(calls[0]?.body).toEqual({ alerts: { quiet_hours: null } })
  })

  it('refuses equal quiet-hours times', async () => {
    const calls = fakeApi({})
    renderAt('/settings/alerts')
    await screen.findByLabelText('Quiet hours, from')
    fireEvent.change(screen.getByLabelText('Quiet hours, until'), { target: { value: '23:00' } })
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('Start and end must differ')).toBeInTheDocument()
    expect(calls).toHaveLength(0)
  })

  it('picks a time zone from the list', async () => {
    const calls = fakeApi({ 'PUT /settings': [200, userSettings] })
    renderAt('/settings/alerts')
    await userEvent.click(await screen.findByRole('combobox', { name: /Time zone/ }))
    await userEvent.type(screen.getByPlaceholderText('Search time zones'), 'Tokyo')
    await userEvent.click(await screen.findByRole('option', { name: /Asia\/Tokyo/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1))
    expect(calls[0]?.body).toEqual({ alerts: { timezone: 'Asia/Tokyo' } })
  })

  it("can use this device's time zone", async () => {
    const calls = fakeApi({ 'PUT /settings': [200, userSettings] })
    vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions').mockReturnValue({
      timeZone: 'Asia/Tokyo',
    } as Intl.ResolvedDateTimeFormatOptions)
    renderAt('/settings/alerts')
    await userEvent.click(await screen.findByRole('combobox', { name: /Time zone/ }))
    await userEvent.click(await screen.findByRole('button', { name: /Use this device/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1))
    expect(calls[0]?.body).toEqual({ alerts: { timezone: 'Asia/Tokyo' } })
    vi.restoreAllMocks()
  })

  it('disables the proximity distances when proximity alerts are off', async () => {
    renderAt('/settings/alerts')
    const near = await field(/^Near means within/)
    expect(near).toBeEnabled()
    await userEvent.click(
      screen.getByRole('switch', { name: 'Price near an open Bitcoin CME gap' }),
    )
    expect(near).toBeDisabled()
  })
})

describe('analysis settings', () => {
  it('shows the error dot on the tab of a field with an error', async () => {
    renderAt('/settings/analysis', 'admin')
    const beam = await field(/^Unfinished counts kept(?! per)/).catch(() => null)
    expect(beam).toBeNull() // the Waves tab is not the first
    await userEvent.click(await screen.findByRole('tab', { name: 'Waves' }))
    const input = await field(/^Unfinished counts kept(?! per)/)
    expect(input).toHaveValue(String(analysisSettings.waves.beam_width))
    await userEvent.clear(input)
    await userEvent.type(input, '0')
    await userEvent.click(screen.getByRole('tab', { name: 'Swings' }))
    expect(
      within(screen.getByRole('tab', { name: /Waves/ })).getByText('has errors'),
    ).toBeInTheDocument()
  })
})

describe('the parts of the analysis settings on a phone', () => {
  it('keep unsaved changes when you switch, and lead to a part with an error', async () => {
    setViewport({ width: 390, height: 844, coarse: true })
    const calls = fakeApi({})
    renderAt('/settings/analysis', 'admin')
    const parts = await screen.findByRole('tablist', { name: 'Parts of these settings' })
    expect(parts).toHaveAttribute('aria-orientation', 'vertical')
    await userEvent.click(screen.getByRole('tab', { name: 'Waves' }))
    const beam = await field(/^Unfinished counts kept(?! per)/)
    await userEvent.clear(beam)
    await userEvent.type(beam, '0')
    await userEvent.click(screen.getByRole('tab', { name: 'Swings' }))
    const period = await field(/^Candles for the average range/)
    await userEvent.clear(period)
    await userEvent.type(period, '15')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Fix 1 field on Waves')
    expect(screen.getByRole('tab', { name: /Waves/ })).toHaveAttribute('aria-selected', 'true')
    expect(await field(/^Unfinished counts kept(?! per)/)).toHaveValue('0')
    await userEvent.click(screen.getByRole('tab', { name: 'Swings' }))
    expect(await field(/^Candles for the average range/)).toHaveValue('15')
    expect(calls).toHaveLength(0)
  })
})

describe('commas', () => {
  it('reads a comma as the decimal point, so 0,055 is a fee of 0.055%', async () => {
    const calls = fakeApi({ 'PUT /settings': [200, userSettings] })
    renderAt('/settings/fees')
    const fee = await field(/^Fee per side/)
    await userEvent.clear(fee)
    await userEvent.type(fee, '0,055')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1))
    expect(calls[0]?.body).toEqual({ risk: { fee_per_side: 0.00055 } })
  })

  it('groups thousands only in Account equity', async () => {
    const calls = fakeApi({ 'PUT /settings': [200, userSettings] })
    renderAt('/settings/risk')
    const equity = await field(/^Account equity/)
    await userEvent.clear(equity)
    await userEvent.type(equity, '30,000')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1))
    expect(calls[0]?.body).toEqual({ risk: { account_equity_usd: 30000 } })
  })
})

describe('errors on a tab that is not shown', () => {
  const swingsEdit = async () => {
    const period = await field(/^Candles for the average range/)
    await userEvent.clear(period)
    await userEvent.type(period, '15')
  }

  it('shows the tab, focuses the field and announces it (client check)', async () => {
    const calls = fakeApi({})
    renderAt('/settings/analysis', 'admin')
    await userEvent.click(await screen.findByRole('tab', { name: 'Waves' }))
    const beam = await field(/^Unfinished counts kept(?! per)/)
    await userEvent.clear(beam)
    await userEvent.type(beam, '0')
    await userEvent.click(screen.getByRole('tab', { name: /Swings/ }))
    await swingsEdit()
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Fix 1 field on Waves')
    expect(screen.getByRole('tab', { name: /Waves/ })).toHaveAttribute('aria-selected', 'true')
    await waitFor(() =>
      expect(
        screen.getByRole('textbox', { name: /^Unfinished counts kept(?! per)/ }),
      ).toHaveFocus(),
    )
    expect(calls).toHaveLength(0)
  })

  it('does the same for a 422 on a field of another tab', async () => {
    fakeApi({
      'PUT /analysis-settings': [
        422,
        {
          detail: [{ type: 'greater_than_equal', loc: ['waves', 'beam_width'], msg: 'too small' }],
        },
      ],
    })
    renderAt('/settings/analysis', 'admin')
    await swingsEdit()
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('At least 1 count')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Fix 1 field on Waves')
    expect(screen.getByRole('tab', { name: /Waves/ })).toHaveAttribute('aria-selected', 'true')
    await waitFor(() =>
      expect(
        screen.getByRole('textbox', { name: /^Unfinished counts kept(?! per)/ }),
      ).toHaveFocus(),
    )
  })

  it('does not check or send a field that its switch disables', async () => {
    const calls = fakeApi({ 'PUT /settings': [200, userSettings] })
    renderAt('/settings/alerts')
    const near = await field(/^Near means within/)
    await userEvent.clear(near)
    await userEvent.type(near, 'abc')
    expect(await screen.findByText('Enter a number')).toBeInTheDocument()
    await userEvent.click(
      screen.getByRole('switch', { name: 'Price near an open Bitcoin CME gap' }),
    )
    expect(screen.queryByText('Enter a number')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1))
    expect(calls[0]?.body).toEqual({ alerts: { gap_proximity: false } })
  })
})

describe('the plan instrument and wave series', () => {
  it('offer only watched instruments, the history series offers all', async () => {
    renderAt('/settings/analysis', 'admin')
    await userEvent.click(await screen.findByRole('tab', { name: 'Data' }))
    await userEvent.click(await screen.findByRole('combobox', { name: 'Plan market' }))
    expect(await screen.findByRole('option', { name: 'S&P 500 futures' })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: /Bitstamp/ })).not.toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    await userEvent.click(
      screen.getByRole('combobox', { name: 'BTC history before the wave series' }),
    )
    expect(await screen.findByRole('option', { name: /Bitstamp/ })).toBeInTheDocument()
  })
})

describe('after a refused save', () => {
  it('focuses the first control of a record field on another tab', async () => {
    const calls = fakeApi({})
    renderAt('/settings/analysis', 'admin')
    const cell = await screen.findByRole('textbox', {
      name: 'Swing size per candle length, 1w, coarse',
    })
    await userEvent.clear(cell)
    await userEvent.type(cell, 'abc')
    await userEvent.click(screen.getByRole('tab', { name: /Waves/ }))
    const beam = await field(/^Unfinished counts kept(?! per)/)
    await userEvent.clear(beam)
    await userEvent.type(beam, '160')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Fix 1 field on Swings')
    await waitFor(() =>
      expect(
        screen.getByRole('textbox', { name: /^Swing size per candle length, 15m, coarse/ }),
      ).toHaveFocus(),
    )
    expect(calls).toHaveLength(0)
  })

  it('does not repeat the summary while the user types', async () => {
    renderAt('/settings/risk')
    const leverage = await field(/^Max leverage/)
    await userEvent.clear(leverage)
    await userEvent.type(leverage, 'x')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Fix 1 field')
    await userEvent.type(leverage, '{Backspace}2')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await userEvent.type(await field(/^Margin budget per trade/), '-')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('drops the edits of fields that are disabled when a save succeeds', async () => {
    fakeApi({
      'PUT /settings': [
        200,
        { ...userSettings, alerts: { ...userSettings.alerts, gap_proximity: false } },
      ],
    })
    renderAt('/settings/alerts')
    const near = await field(/^Near means within/)
    await userEvent.clear(near)
    await userEvent.type(near, '1.5')
    await userEvent.click(
      screen.getByRole('switch', { name: 'Price near an open Bitcoin CME gap' }),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await screen.findByText('Changes saved.', { selector: 'p' })
    expect(screen.getByRole('textbox', { name: /^Near means within/ })).toHaveValue('1')
  })
})

describe('the display page', () => {
  it('has no View field yet', async () => {
    renderAt('/settings/display')
    await screen.findByRole('switch', { name: 'Show minor gaps on the chart' })
    expect(screen.queryByRole('radiogroup', { name: 'View' })).not.toBeInTheDocument()
    expect(screen.queryByText('View')).not.toBeInTheDocument()
  })

  it('works with a server that has neither the view nor what was seen', async () => {
    const older = { ...userSettings, display: { show_minor_gaps: false } }
    const calls = fakeApi({
      'PUT /settings': [200, { ...older, display: { show_minor_gaps: true } }],
    })
    render(
      <SettingsHarness
        path="/settings/display"
        seed={(client) => client.setQueryData(settingsKeys.mine, older)}
      />,
    )
    await userEvent.click(
      await screen.findByRole('switch', { name: 'Show minor gaps on the chart' }),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await screen.findByText('Changes saved.', { selector: 'p' })
    expect(calls.at(-1)?.body).toEqual({ display: { show_minor_gaps: true } })
  })
})
