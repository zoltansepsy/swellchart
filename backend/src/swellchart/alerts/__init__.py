"""Alerts (spec: Alerts (Telegram); milestone M6).

The worker's engine turns new `event` rows into each user's `alert` rows (with deduplication and
quiet hours), the gap proximity job adds its own, the sender delivers them to the user's linked
chat, and the bot links chats by one-time code.
"""
