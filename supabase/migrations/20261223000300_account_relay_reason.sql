-- The account sync can go through a relay with a fixed address; its tunnel has its own failure (#85).
-- Mirrored in swellchart/domain.py (AccountReason).
alter table exchange_account drop constraint exchange_account_reason_known;
alter table exchange_account add constraint exchange_account_reason_known check (reason is null or reason in (
  'not_read_only', 'third_party_key', 'can_withdraw', 'ip_not_bound', 'sealing_key_changed',
  'key_rejected', 'key_expired',
  'ip_mismatch', 'missing_permission', 'not_unified', 'restricted',
  'rate_limited', 'unavailable', 'relay_down', 'clock', 'unexpected_answer'
));
