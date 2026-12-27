-- The price moves: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(8);

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.price_move'::regclass, 'public.price_move_headline'::regclass)),
  'row level security is on for the price moves');
select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name in ('price_move', 'price_move_headline')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on the price moves');

create function pg_temp.move(direction text, ended text, to_price text) returns text
language sql as $f$
  select format('insert into price_move (instrument_id, direction, window_minutes, started_at, '
    'ended_at, from_price, to_price, size, usual, threshold, detected_at) '
    'select id, %L, 5, %L::timestamptz - interval ''3 minutes'', %L, 100, %L, 0.016, 0.001, '
    '0.012, %L from instrument where key = ''BTCUSDT@bybit-perp''',
    direction, ended, ended, to_price, ended);
$f$;
select lives_ok(pg_temp.move('down', '2027-01-13T13:00:00Z', '98.4'), 'a move inserts');
select throws_ok(pg_temp.move('down', '2027-01-13T13:00:00Z', '97'), '23505', null,
  'one move for a market and minute');
select throws_ok(pg_temp.move('sideways', '2027-01-13T14:00:00Z', '98.4'), '23514', null,
  'a move goes up or down');
select throws_ok(pg_temp.move('down', '2027-01-13T14:00:00Z', '0'), '23514', null,
  'a price is positive');

insert into news_headline (source, item_key, version, title, link, received_at, live, listed_at,
  about, topic)
values ('coindesk', 'move-test', 1, 'Invented', 'https://coindesk.com/a',
  '2027-01-13T13:00:00Z', false, '2027-01-13T13:00:00Z', '{bitcoin}', 'etf');
insert into price_move_headline (move_id, headline_id, at_detection)
select m.id, h.id, true from price_move m, news_headline h where h.item_key = 'move-test';
select is((select count(*) from price_move_headline), 1::bigint, 'a headline stands beside it');
delete from news_headline where item_key = 'move-test';
select is((select count(*) from price_move_headline), 0::bigint, 'and goes with the headline');

select * from finish();
rollback;
