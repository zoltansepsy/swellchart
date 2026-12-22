"""Backtester (spec: Backtesting, calibration and testing; milestone M7).

Walk-forward replay that imports the same pipeline as the live worker, plan simulation on 1m data
and metrics. Modules:

- `model`: the data shapes; `chunks`: the yearly chunks and the bar closes to replay;
- `sources`: stored history; `market`: the market reader that hides the future;
- `adapters`: in-memory stores and readers the pipeline steps get in a replay;
- `replay`: one chunk, through the real pipeline steps; `simulate`: plans on later 1m bars;
- `metrics`: the report; `store`: runs and their results; `service` and `__main__`: the on-demand
  service that works through queued runs.

Calibration and weight tuning are #29.
"""
