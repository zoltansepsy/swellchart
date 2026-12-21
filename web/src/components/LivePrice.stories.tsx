import { useEffect, useState } from 'react'

import preview from '../../.storybook/preview'
import { LivePrice } from './LivePrice'

const meta = preview.meta({
  title: 'Live/LivePrice',
  component: LivePrice,
  tags: ['autodocs'],
  args: { value: 104250.5, decimals: 2 },
})

export const Default = meta.story({})

function DirectionsDemo() {
  const [up, setUp] = useState(104250.5)
  const [down, setDown] = useState(104250.5)
  useEffect(() => {
    const id = setTimeout(() => {
      setUp(104262.25)
      setDown(104231)
    }, 50)
    return () => clearTimeout(id)
  }, [])
  return (
    <div className="flex flex-col gap-2 text-sm">
      <div className="flex gap-3">
        <span className="w-12 text-muted-foreground">Up</span>
        <LivePrice value={up} decimals={2} />
      </div>
      <div className="flex gap-3">
        <span className="w-12 text-muted-foreground">Down</span>
        <LivePrice value={down} decimals={2} />
      </div>
    </div>
  )
}

/** One price rises and one falls right after mount, so the arrows show in a screenshot. */
export const Directions = meta.story({ render: () => <DirectionsDemo /> })

function Walk() {
  const [value, setValue] = useState(104250.5)
  useEffect(() => {
    const id = setInterval(() => setValue((v) => v + (Math.random() - 0.5) * 40), 1000)
    return () => clearInterval(id)
  }, [])
  return <LivePrice value={Math.round(value * 100) / 100} decimals={2} />
}

/** Random walk every second, for manual review only. */
export const Ticking = meta.story({ render: () => <Walk /> })
