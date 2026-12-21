"""Bybit account sync (spec: Bybit account sync; milestone M9, after v1).

Read-only: equity, open positions, executions and fee tier from the owner's Bybit account. Only
the worker holds the key, and it refuses any key that is not read-only. Nothing here may place,
change or cancel orders, change leverage or margin mode, or move funds.
"""
