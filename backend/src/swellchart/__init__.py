"""Swellchart: market data, gap ledger, Elliott Wave scenarios and trade plans.

See docs/technical-specification.md for the full design.
"""

__version__ = "0.1.0"

# Recorded on every scenario snapshot (spec: Core tables). Bump it whenever a change to the
# engines can change their output, so stored snapshots stay reproducible.
ENGINE_VERSION = "0.3.0"
