begin;
select plan(4);

select lives_ok(
  $$ insert into news_source (source, tried_at, next_try_at, switched_off) values ('tree', now(), now(), true)
     on conflict (source) do update set switched_off = true $$,
  'the fast source can be switched off before it was ever read');
select throws_ok(
  $$ insert into news_source (source, tried_at, next_try_at, read_at, switched_off)
     values ('sec', now(), now(), now(), true) $$,
  '23514', null, 'no other source is switched off');
delete from news_source;
select throws_ok(
  $$ insert into news_source (source, tried_at, next_try_at) values ('tree', now(), now()) $$,
  '23514', null, 'a row is read, failed or switched off');
select lives_ok(
  $$ insert into news_source (source, tried_at, next_try_at, read_at) values ('tree', now(), now(), now()) $$,
  'a read row is in use unless it says otherwise');

select * from finish();
rollback;
