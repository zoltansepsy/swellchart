import preview from '../../.storybook/preview'
import { ProgressBar } from './ProgressBar'

const meta = preview.meta({
  title: 'Components/ProgressBar',
  component: ProgressBar,
  tags: ['autodocs'],
})

export const Steps = meta.story({
  args: { value: 0.4, label: 'Progress' },
  render: () => (
    <div className="flex w-64 flex-col gap-3">
      {[0, 0.4, 0.999, 1].map((value) => (
        <ProgressBar key={value} value={value} label={`At ${value}`} />
      ))}
    </div>
  ),
})
