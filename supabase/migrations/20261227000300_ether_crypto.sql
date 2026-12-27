-- Ether: Binance's spot pair and Bybit's linear perpetual, candles only (issue #142).
--
-- watched = false (the column defaults to true): nobody can pick them in the app until their
-- history is loaded and the screens can show a second asset. No trade is planned on ether and no
-- waves are counted on it, so nothing else needs a row. Tick sizes are checked against the venues;
-- sources are in docs/decisions.md.

insert into instrument (symbol, venue, kind, tick_size, multiplier, watched) values
  ('ETHUSDT', 'binance', 'spot', 0.01, 1, false),
  ('ETHUSDT', 'bybit', 'perp', 0.01, 1, false)
on conflict (symbol, venue, kind) do nothing;
