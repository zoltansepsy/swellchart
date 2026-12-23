-- Journal (#34): the web app gives every entry its own key, so an entry whose answer was lost can
-- be sent again and is stored once. Old rows, and requests of an older web app, have none.
-- Nullable without a default: safe on a table with rows, and the previous API version ignores it.
-- Access is unchanged.

alter table journal add column entry_key uuid;

-- Per user: a key says nothing about another member's entries.
create unique index journal_entry_key on journal (user_id, entry_key) where entry_key is not null;

comment on column journal.entry_key is 'Made by the browser, one per entry: the same key is stored once.';
