import preview from '../../.storybook/preview'
import { Fact, FactGrid } from './Fact'
import { Fold } from './Fold'

const meta = preview.meta({ title: 'Words/Fact', component: Fact, tags: ['autodocs'] })

/** A card as the screens use the parts: facts, then folds. All figures are made up. */
export const Card = meta.story({
  args: { term: 'stop', value: '94,950.0' },
  render: () => (
    // Room above, where a card opens.
    <div className="mt-48 flex max-w-xl flex-col gap-3 rounded-lg border bg-card p-4">
      <FactGrid>
        <Fact term="entry" value="96,980.0" note="limit order" />
        <Fact term="stop" value="94,950.0" note="2.1% ↓" tone="invalidation" />
        <Fact term="target" label="Target 1" value="104,600.0" note="7.9% ↑" tone="target" />
        <Fact term="liquidation" value="≈ 87,200.0" note="10.1% ↓" tone="invalidation" />
      </FactGrid>
      <div>
        <Fold id="story-targets" title="Targets 2 and 3" summary="109,900.0 and 114,200.0">
          <p className="text-sm">109,900.0 and 114,200.0</p>
        </Fold>
        <Fold id="story-ruler" title="Risk ruler" term="ruler" summary="stop 2.1% ↓" pro="closed">
          <p className="text-sm">The ruler</p>
        </Fold>
      </div>
    </div>
  ),
})
