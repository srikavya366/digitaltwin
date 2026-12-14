"""Service and money at risk, kept apart so nothing is counted twice.

Shared by both engines. Works on plain numbers the engine has already
solved; it decides nothing.

For each customer segment:

  units at risk     units not delivered on their due date (late or never),
                    oldest order served first. Each unit is counted once.
  revenue at risk   units at risk x price. Exposure, not a loss.
    recovered late  delivered inside the horizon after the due date
    still open      owed on the last day
      confirmed loss   still open x lost share   (revenue and contribution gone)
      carried over     still open x (1 - lost share)  (delivered after the horizon)

  revenue at risk = recovered late + confirmed loss + carried over, by construction.
"""


def on_time_units(demand_by_day, delivered_by_day, days):
    """FIFO: a delivery first clears the oldest open order."""
    cum_del = cum_dem = 0.0
    on_time = 0.0
    for d in days:
        prev_dem = cum_dem
        cum_dem += demand_by_day.get(d, 0.0)
        cum_del += delivered_by_day.get(d, 0.0)
        on_time += max(0.0, min(demand_by_day.get(d, 0.0), cum_del - prev_dem))
    return on_time


def segment_risk(demand_by_day, delivered_by_day, days, price, contribution,
                 lost_share):
    demand = sum(demand_by_day.get(d, 0.0) for d in days)
    delivered = sum(delivered_by_day.get(d, 0.0) for d in days)
    on_time = on_time_units(demand_by_day, delivered_by_day, days)
    at_risk = demand - on_time
    still_open = max(0.0, demand - delivered)
    recovered_late = at_risk - still_open
    lost = still_open * lost_share
    return dict(
        demand=demand, delivered=delivered, on_time=on_time,
        units_at_risk=at_risk, recovered_late=recovered_late,
        still_open=still_open, units_lost=lost, units_carried=still_open - lost,
        revenue_at_risk=at_risk * price,
        revenue_recovered_late=recovered_late * price,
        revenue_lost=lost * price,
        revenue_carried=(still_open - lost) * price,
        contribution_lost=lost * contribution,
    )


def total(rows):
    """Sum the per-segment rows into one."""
    first = next(iter(rows.values()))
    return {k: sum(r[k] for r in rows.values())
            for k, v in first.items() if isinstance(v, (int, float))}
