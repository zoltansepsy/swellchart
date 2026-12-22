"""Which calibrated figure a count or a plan is shown with, if any (spec: relative likelihood until
calibrated, then calibrated probability with sample size). Pure.

The caller passes only a calibration that is valid for the current settings (`apply.stale_reasons`);
what is left to check is that the count or plan itself was made by that engine and those settings,
and that it is of the kind the curves were fitted on.
"""

from __future__ import annotations

from dataclasses import dataclass

from swellchart.calibration.isotonic import clip, curve_for, lookup
from swellchart.calibration.model import CalibrationRow
from swellchart.contract import CalibratedLikelihood
from swellchart.domain import CalibrationBasis, Timeframe
from swellchart.planner.plans import PlanDraft
from swellchart.waves.snapshot import Snapshot


@dataclass(frozen=True, slots=True)
class Calibrator:
    row: CalibrationRow | None = None  # None: nothing valid is in force
    shown: int = 0  # `waves.shown_per_timeframe`

    def for_snapshot(self, s: Snapshot) -> CalibratedLikelihood | None:
        """Counts were fitted as they were first shown: one of the shown counts of its timeframe,
        still in progress, with targets and none reached."""
        if not (
            s.current
            and s.rank is not None
            and s.rank <= self.shown
            and s.in_progress
            and s.targets
            and s.targets_hit == 0
        ):
            return None
        return self._figure(
            CalibrationBasis.COUNTS,
            s.timeframe,
            s.relative_confidence,
            s.engine_version,
            s.settings_hash,
        )

    def for_plan(self, plan: PlanDraft) -> CalibratedLikelihood | None:
        """The curve was fitted on plans that passed the run's reward-to-risk filter, so a plan
        below it has none. Nor have plans made before the version and hash were kept with them."""
        fitted = None if self.row is None else self.row.fitted_on
        if fitted is None or plan.rr_tp1 < fitted.min_reward_to_risk:
            return None
        ref = plan.scenario
        return self._figure(
            CalibrationBasis.PLANS,
            ref.timeframe,
            ref.relative_confidence,
            ref.engine_version,
            ref.settings_hash,
        )

    def _figure(
        self,
        basis: CalibrationBasis,
        tf: Timeframe,
        confidence: float,
        engine_version: str | None,
        settings_hash: str | None,
    ) -> CalibratedLikelihood | None:
        row = self.row
        if row is None or row.curves is None or row.method is None:
            return None
        if engine_version != row.engine_version or settings_hash != row.settings_hash:
            return None
        curve = curve_for(row.curves, basis, tf)
        block = None if curve is None else lookup(curve.blocks, confidence)
        if curve is None or block is None:
            return None
        return CalibratedLikelihood(
            probability=clip(block.rate),
            sample_size=block.n,
            low=clip(block.ci_low),  # as the figure, which must lie inside it
            high=clip(block.ci_high),
            basis=basis,
            pooled=curve.pooled,
            timeframes=curve.timeframes,
            method=row.method,
        )


NO_CALIBRATION = Calibrator()
