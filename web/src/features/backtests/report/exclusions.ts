/** Why a count or a plan is in no sample (calibration/observations.py), in plain words. */
const REASONS: Record<string, string> = {
  not_recorded: 'recorded before this was tracked',
  no_open_target: 'with no target left when first shown',
  target_before_shown: 'whose target was reached before they were shown',
  unresolved: 'that price had not decided when the run ended',
  expired: 'that expired',
  missed: 'that were missed',
  open: 'still open',
  unknown: 'whose result is unknown',
}

export const exclusionText = (reason: string) => REASONS[reason] ?? reason.replaceAll('_', ' ')
