"""Run the twin every day on a rolling horizon.

Each morning the twin is rebuilt from whatever the source systems last said,
re-planned over the next 14 days, and its recommendation written to the log.
Nothing is carried over between runs except the decision record: the plan is
always rebuilt from the current position, never patched.

Where a feed has sent nothing new, the last known value is carried forward.
That is the stated assumption until live connections exist, and it is logged
per field so a stale feed is visible rather than silent.
"""
import csv, os, datetime as dt
from collections import defaultdict

import config as C, engine, forecast

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
HOR = C.HORIZON                   # day numbers the engine speaks: 61..74
LOOKBACK_LEADTIME = 120


def _read(name):
    with open(os.path.join(DATA, name), encoding='utf-8') as f:
        return list(csv.DictReader(f))


def _latest_on_or_before(rows, as_of, date_key, group_keys):
    """Persistence: carry the last observed value forward when a feed is quiet."""
    best = {}
    for r in rows:
        d = dt.date.fromisoformat(r[date_key])
        if d > as_of:
            continue
        key = tuple(r[k] for k in group_keys)
        if key not in best or d > best[key][0]:
            best[key] = (d, r)
    return {k: v for k, (d, v) in best.items()}, {k: d for k, (d, v) in best.items()}


def build_inputs(as_of, lead_quantile='p50', demand_case='point'):
    """Assemble the twin's inputs for a planning run made on `as_of`.

    Horizon day 61 is as_of + 1, through day 74 = as_of + 14.
    """
    day_of = {HOR[i]: as_of + dt.timedelta(days=i + 1) for i in range(len(HOR))}
    date_to_day = {v: k for k, v in day_of.items()}
    staleness = {}

    # --- inventory: last snapshot at or before as_of
    inv_rows = _read('inventory_snapshots.csv')
    inv, inv_dates = _latest_on_or_before(inv_rows, as_of, 'date', ['node', 'material'])
    opening = {m: int(inv[('PLANT', m)]['on_hand']) for m in C.COMPONENTS
               if ('PLANT', m) in inv}
    if inv_dates:
        staleness['inventory'] = (as_of - max(inv_dates.values())).days

    # --- open purchase orders still to land
    arrivals = defaultdict(dict)
    if opening:
        arrivals[HOR[0]] = dict(opening)
    latest_po = None
    for r in _read('receipts_history.csv'):
        ordered = dt.date.fromisoformat(r['order_date'])
        if ordered > as_of:
            continue
        latest_po = ordered if latest_po is None else max(latest_po, ordered)
        arrive = dt.date.fromisoformat(r['actual_arrival'])
        if arrive <= as_of:
            continue                      # already in the inventory snapshot
        lead_adj = 0
        if lead_quantile != 'actual':
            lt = forecast.lead_time(LOOKBACK_LEADTIME, as_of).get(r['lane'])
            if lt:
                lead_adj = lt[lead_quantile] - lt['planned']
            arrive = dt.date.fromisoformat(r['promised_arrival']) + dt.timedelta(days=lead_adj)
        if arrive in date_to_day:
            d = date_to_day[arrive]
            arrivals[d][r['material']] = arrivals[d].get(r['material'], 0) + int(r['quantity'])
    if latest_po:
        staleness['purchase_orders'] = (as_of - latest_po).days

    # --- finished packs already built, landing in the first two days
    prod = {dt.date.fromisoformat(r['date']): int(r['actual_units'])
            for r in _read('production_history.csv')
            if dt.date.fromisoformat(r['date']) <= as_of}
    pipeline = {}
    for back, day in ((1, HOR[0]), (0, HOR[1])):
        made = prod.get(as_of - dt.timedelta(days=back), 0)
        if made:
            pipeline[day] = pipeline.get(day, 0) + made

    # --- capacity from observed availability
    avail = forecast.capacity_availability(as_of)
    factor = avail['p10'] if lead_quantile == 'p80' else avail['mean']
    capacity = {d: int(round(C.BUILD_CAPACITY * factor)) for d in HOR}

    # --- demand from the forecast layer
    fc = forecast.forecast_demand(ahead=len(HOR), as_of=as_of)
    demand = {}
    for seg in C.SEGMENTS:
        vals = fc.get(seg, {}).get(demand_case, [0] * len(HOR))
        demand[seg] = {d: int(vals[i]) for i, d in enumerate(HOR)}

    return dict(arrivals=dict(arrivals), pipeline=pipeline, capacity=capacity,
                demand=demand, recovery=engine.base_inputs()['recovery'],
                note=f'as of {as_of.isoformat()}',
                staleness=staleness,
                methods={s: fc[s]['method'] for s in fc},
                lead=forecast.lead_time(LOOKBACK_LEADTIME, as_of))


def run_day(as_of, lead_quantile='p50'):
    inp = build_inputs(as_of, lead_quantile)
    plan = engine.optimise(inp, use=('air', 'overtime', 'alternate', 'reposition'),
                           label=f'{as_of}-{lead_quantile}')
    if plan['status'] != 'optimal':
        return None
    acted = {k: v for k, v in (('air', plan['air_kits']), ('alt', plan['alt_kits']),
                               ('reposition', plan.get('repo_packs', 0)),
                               ('overtime', plan['overtime_packs'])) if v > 0.5}
    return dict(
        as_of=as_of.isoformat(), lead_basis=lead_quantile,
        demanded=round(sum(sum(v.values()) for v in inp['demand'].values())),
        delivered=round(plan['delivered_total']),
        fill_rate=round(plan['delivered_total']
                        / max(1, sum(sum(v.values()) for v in inp['demand'].values())), 4),
        net=round(plan['net']),
        recovery_cost=round(plan['recovery_cost']),
        revenue_at_risk=round(plan['risk_total']['revenue_at_risk']),
        confirmed_loss=round(plan['risk_total']['revenue_lost']),
        tier1_shortfall=round(sum(plan['tier1_shortfall'].values())),
        actions='; '.join(f'{k} {v:,.0f}' for k, v in acted.items()) or 'none',
        lead_p50=inp['lead'].get('L_C1', {}).get('p50'),
        lead_p80=inp['lead'].get('L_C1', {}).get('p80'),
        inventory_stale_days=inp['staleness'].get('inventory', ''),
        po_stale_days=inp['staleness'].get('purchase_orders', ''),
        demand_methods=','.join(f'{k}:{v}' for k, v in sorted(inp['methods'].items())),
    )


def run_range(start, end, bases=('p50', 'p80'), every=1):
    rows, d = [], start
    while d <= end:
        for b in bases:
            r = run_day(d, b)
            if r:
                rows.append(r)
        d += dt.timedelta(days=every)
    if rows:
        path = os.path.join(DATA, 'daily_runs.csv')
        with open(path, 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader(); w.writerows(rows)
        return path, rows
    return None, []


if __name__ == '__main__':
    import sys
    import history as H

    # Replay the whole span the history actually covers, rather than a fixed
    # window. With the real-event history that means 2021 onward, so the
    # replay passes through the Suez blockage, Yantian, Vietnam, Ningbo and
    # the Red Sea diversions instead of sitting in a quiet year.
    first = H.START + dt.timedelta(days=30)          # warm-up
    last = H.START + dt.timedelta(days=H.DAYS - 1 - 14)   # leave the horizon room
    every = int(sys.argv[1]) if len(sys.argv) > 1 else max(1, (last - first).days // 110)

    print(f'Replaying {first} to {last}, every {every} days')
    path, rows = run_range(first, last, every=every)
    p50 = [r for r in rows if r['lead_basis'] == 'p50']
    p80 = [r for r in rows if r['lead_basis'] == 'p80']
    print(f'{len(rows)} runs written to {path}\n')
    for name, rs in (('plan on P50 lead time', p50), ('plan on P80 lead time', p80)):
        if not rs:
            continue
        print(f'{name}: mean fill {sum(r["fill_rate"] for r in rs)/len(rs):.1%}   '
              f'mean net {sum(r["net"] for r in rs)/len(rs):>12,.0f}   '
              f'days escalating {sum(1 for r in rs if r["tier1_shortfall"] > 0)}/{len(rs)}')
