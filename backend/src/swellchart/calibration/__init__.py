"""Calibration and guideline weight tuning (spec: Backtesting, calibration and testing >
Calibration and weight tuning).

A backtest's outcomes say how often a count with a given relative likelihood reached its first
target. `isotonic` fits that curve, `rescore` and `tune` search for better guideline weights
without replaying, `report` puts both together, `apply` says when the result may be put in force
and `serve` which figure a count or a plan shows. Nothing here starts a backtest.
"""
