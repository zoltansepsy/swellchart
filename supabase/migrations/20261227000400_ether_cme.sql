-- CME ether futures (ETH), and micro ether (MET) to fill its missing minutes, as MBT fills BTC's
-- (issue #142).
--
-- Both are hidden (watched = false), and nothing is bought from Databento until ETH is added to
-- the active products (data.cme_products). tick_size is today's: CME raised it from 0.25 to 0.50
-- on 2021-12-06. Sources are in docs/decisions.md. multiplier = units of ether per contract.

insert into instrument (symbol, venue, kind, tick_size, multiplier, session_profile_id, watched)
values
  ('ETH', 'cme', 'continuous', 0.5, 50, 'cme-crypto', false),
  ('MET', 'cme', 'continuous', 0.5, 0.1, 'cme-crypto', false)
on conflict (symbol, venue, kind) do nothing;

-- Only the label: the hours are the same.
update session_profile set name = 'CME crypto (BTC, MBT, ETH, MET)' where id = 'cme-crypto';
