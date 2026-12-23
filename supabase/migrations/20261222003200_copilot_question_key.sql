-- Copilot (UI·9, #32): the web app gives every question its own key, so that a question sent twice
-- is answered once and a lost answer can be asked for by name. Old rows have none.

alter table copilot_message add column question_key uuid;

alter table copilot_message add constraint copilot_message_question_key_on_question
  check (question_key is null or role = 'user');

-- Per user: a key tells nobody anything about another member's questions.
create unique index copilot_message_question_key
  on copilot_message (user_id, question_key)
  where question_key is not null;
