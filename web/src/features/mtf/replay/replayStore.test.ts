import { beforeEach, describe, expect, it } from 'vitest'

import { replayActiveFor, useReplay } from '@/features/mtf/replay/replayStore'

beforeEach(() => {
  useReplay.getState().exit()
  localStorage.clear()
})

describe('useReplay', () => {
  it('start sets the instrument and the frozen clock, with no time and no playback', () => {
    useReplay.getState().setPlaying(true)
    useReplay.getState().start('BTC', 5000)
    expect(useReplay.getState()).toMatchObject({
      instrument: 'BTC',
      now: 5000,
      time: null,
      playing: false,
    })
  })

  it('is active only for the instrument it started on', () => {
    useReplay.getState().start('BTC', 1)
    expect(replayActiveFor('BTC')(useReplay.getState())).toBe(true)
    expect(replayActiveFor('ETH')(useReplay.getState())).toBe(false)
    expect(replayActiveFor(null)(useReplay.getState())).toBe(false)
  })

  it('sets the time, the speed and playback, and exit resets all of it', () => {
    const r = useReplay.getState()
    r.start('BTC', 1)
    r.setTime(900)
    r.setSpeed(4)
    r.setPlaying(true)
    expect(useReplay.getState()).toMatchObject({ time: 900, speed: 4, playing: true })
    useReplay.getState().exit()
    expect(useReplay.getState()).toMatchObject({
      instrument: null,
      time: null,
      now: null,
      playing: false,
    })
  })

  it('writes nothing to storage', () => {
    useReplay.getState().start('BTC', 1)
    useReplay.getState().setTime(10)
    expect(localStorage.length).toBe(0)
  })
})
