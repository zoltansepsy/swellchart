-- Reference data: the instruments v1 needs (spec: Data layer › Sources; Domain facts 3 and 4).
--
-- `key` is generated as symbol@venue-kind and must match the settings defaults
-- (swellchart.settings.DataSettings). Tick sizes and multipliers are checked against the venues;
-- sources are in docs/decisions.md. multiplier = units of the underlying per contract.
-- Session profiles arrive with M2 (#15): session_profile_id stays null until then.
--
-- watched = members can pick the instrument in the app. Bitstamp's daily history only extends the
-- Binance wave series before Aug 2017, and MBT only fills minutes missing from CME BTC, so neither
-- is watched.

insert into instrument (symbol, venue, kind, tick_size, multiplier, watched) values
  -- Wave-analysis series for BTC.
  ('BTCUSDT', 'binance', 'spot', 0.01, 1, true),
  -- Plan instrument: Bybit's linear perpetual, quantity in BTC.
  ('BTCUSDT', 'bybit', 'perp', 0.1, 1, true),
  -- Daily history back to 2011, used before the Binance series starts.
  ('BTCUSD', 'bitstamp', 'spot', 0.01, 1, false),
  -- CME continuous front month, unadjusted (TradingView's BTC1!, ES1!, ...).
  ('BTC', 'cme', 'continuous', 5, 5, true),
  ('MBT', 'cme', 'continuous', 5, 0.1, false),
  ('ES', 'cme', 'continuous', 0.25, 50, true),
  ('NQ', 'cme', 'continuous', 0.25, 20, true),
  ('GC', 'cme', 'continuous', 0.1, 100, true),
  ('CL', 'cme', 'continuous', 0.01, 1000, true)
on conflict (symbol, venue, kind) do nothing;
