"""Trade planner (spec: Trade planner; milestone M6): setups, plans, lifecycle, store and step
(the plans pipeline step), with sizing and exchange from #7.

Turns qualifying scenarios into plans: entry, stop beyond the invalidation price, targets, size,
leverage and the liquidation check. Suggests only; never places orders.
"""
