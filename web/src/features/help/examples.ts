/** Examples for the help panel, all with made-up numbers. */
import type { TermKey } from '@/features/help/terms'

export const EXAMPLES: Partial<Record<TermKey, string>> = {
  change: 'The day before ended at 100,000 and price is now 101,000: +1.00% today.',
  approx:
    'A stop of 98,050 on the perpetual, with the perpetual 50 above spot, is drawn on a spot chart as ≈ 98,000.',
  'price-difference': 'Spot at 100,000 and the perpetual at 100,050: the difference is 50.',
  ranking:
    'Three counts with 14%, 9% and 6%: the first is ranked ahead of the others. None of these says how often a count comes true.',
  filled:
    'A gap from 90,000 to 92,000, with price back down from above as far as 91,000, is 50% filled.',
  away: 'Price at 100,000 and a level at 95,000: the level is 5% away, ↓.',
  liquidation:
    'A long from 100,000 with 10 times leverage is closed by the exchange a little above 90,000.',
  leverage: 'A position worth $5,000 with $500 set aside for it has a leverage of 10×.',
  size: 'Entry 100,000, stop 98,000, planned risk $100: a little under 0.05 BTC, because fees and slippage count too.',
  'position-value': '0.05 BTC at 100,000 is worth $5,000.',
  'planned-risk': 'With $10,000 and 1% risk per trade, a plan loses about $100 if its stop is hit.',
  'reward-to-risk':
    'You lose $100 at the stop, and target 1 brings $200 after fees: reward to risk 2.0 to 1.',
  r: 'You risk $100. A result of 1.5 times the risk is $150 won; −1.0 times is $100 lost.',
  'portfolio-guard':
    'Two plans that risk $100 each and a position with $150 at risk add up to $350.',
  'long-to-short': '1.50 means three accounts bet on a rise for every two that bet on a fall.',
  'size-limit': 'A size limit of 60% on $10,000 allows a long position of up to $6,000.',
  won: 'Of 10 closed trades, 4 reached target 1 before the stop: share won 40%.',
  'average-result': 'Three trades of +2, −1 and −1 times the risk average 0: nothing won or lost.',
  'result-per-plan':
    'Four plans: one made +2, one lost −1 and two never filled. Result per plan: +0.25.',
  'worst-drop':
    'The running total rose to +6, fell to +2 and rose again: the worst drop was 4 times the risk.',
}
