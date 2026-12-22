# Golden wave counts

Hand-labelled Elliott Wave counts on real BTC history, used to check the engine against the
owner's own reading of the chart. Drop one JSON file per labelled stretch into this folder.

## File name

`<instrument>-<tf>-<yyyymmdd>-<pattern>.json`, for example `btcusdt-1d-20201004-impulse.json`
(the date is the start of the count, P0).

## Fields

| Field | Required | Meaning |
| --- | --- | --- |
| `name` | yes | A short title for the count |
| `instrument` | yes | Instrument key, e.g. `BTCUSDT@binance-spot` |
| `timeframe` | yes | `15m`, `1h`, `4h`, `1d` or `1w` |
| `degree` | yes | `Cycle`, `Primary`, `Intermediate`, `Minor`, `Minute` or `Minuette` (sets log or linear) |
| `pattern` | yes | `impulse`, `zigzag` or `flat` |
| `direction` | yes | `up` or `down` |
| `points` | yes | `[{"ts": "<ISO 8601 UTC>", "price": <number>}]`, P0 first, then P1, P2, ... The kinds alternate, starting with a low for `up` and a high for `down` |
| `last_in_progress` | no (false) | `true` when the last point is the unfinished wave's extreme so far |
| `finer` | no | The finer-degree pivots inside the waves, `[{"ts", "price", "kind": "H" or "L"}]`, in time order. Needed for a truncated fifth (it must show five subwaves) and used to check every other wave's subdivision |
| `source` | no | Where the count comes from (chart link, book, your own notes) |
| `notes` | no | Anything worth remembering about the count |

`ts` is the bar's opening time (UTC) of the bar holding the extreme, `price` the extreme itself
(the high of a high pivot, the low of a low pivot).

## What is checked

- Today (#19): every count passes the engine's hard rules, as `validate` judges them. A failure
  names the rule that broke.
- Later (#20): the count ranks in the engine's top 5 scenarios for its stretch of stored candles.

v1 limitation (lifted by #23): the engine has no diagonal or triangle fits. In `finer`, a five that
fails only on the wave 4 / wave 1 overlap (a possible diagonal) and a three of five legs or more
that is no zigzag or flat (a possible triangle) count as unchecked, not as failures.

`example.json.sample` shows the layout with made-up prices. It has no `.json` suffix, so it is
never run as a case.
