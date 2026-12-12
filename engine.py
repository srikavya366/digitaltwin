"""Baseline simulator and time-phased optimiser for the ABC digital twin.

Both run on the same inputs. A scenario is a change to those inputs, nothing more.
"""
from copy import deepcopy
import lp
import config as C


# --------------------------------------------------------------- inputs
def base_inputs():
    return dict(
        arrivals={d: dict(v) for d, v in C.COMPONENT_ARRIVALS.items()},
        pipeline=dict(C.FINISHED_PIPELINE),
        capacity={d: C.BUILD_CAPACITY for d in C.HORIZON},
        demand=C.demand_table(),
        recovery=deepcopy(C.RECOVERY),
        note='baseline',
    )


def apply_disruption(inp, kind, **kw):
    """A disruption is one change to one input. Returns a new inputs dict."""
    x = deepcopy(inp)
    if kind == 'shipment_delay':
        frm, to = kw['from_day'], kw['to_day']
        moved = x['arrivals'].pop(frm, {})
        tgt = x['arrivals'].setdefault(to, {})
        for k, v in moved.items():
            tgt[k] = tgt.get(k, 0) + v
        x['note'] = f'day-{frm} shipment held to day {to}'
    elif kind == 'capacity_cut':
        for d in range(kw['start'], kw['end'] + 1):
            if d in x['capacity']:
                x['capacity'][d] = int(round(x['capacity'][d] * (1 - kw['severity'])))
        x['note'] = (f"capacity cut {int(kw['severity']*100)}% "
                     f"days {kw['start']}-{kw['end']}")
    elif kind == 'material_shortage':
        day, comp, frac = kw['day'], kw['component'], kw['severity']
        if day in x['arrivals'] and comp in x['arrivals'][day]:
            x['arrivals'][day][comp] = int(round(x['arrivals'][day][comp] * (1 - frac)))
        x['note'] = f'{comp} receipt on day {day} cut {int(frac*100)}%'
    else:
        raise ValueError(kind)
    return x


# ------------------------------------------------- deterministic simulator
def simulate(inp, segments=('EV',)):
    """FIFO walk of the grid. No recovery options, no optimisation.

    This is the validation harness: it must reproduce the published
    three-component workbook exactly for the EV-only baseline.
    """
    stock = {c: 0 for c in C.COMPONENTS}
    built = {}
    rows = []
    cum_supply = 0
    cum_dem = {s: 0 for s in segments}
    backlog_units = 0
    for d in C.HORIZON:
        for c in C.COMPONENTS:
            stock[c] += inp['arrivals'].get(d, {}).get(c, 0)
        buildable = min(stock[c] // C.BOM[c] for c in C.COMPONENTS)
        make = min(buildable, inp['capacity'][d])
        for c in C.COMPONENTS:
            stock[c] -= make * C.BOM[c]
        built[d] = make

        arriving = built.get(d - C.LEAD_BUILD_TO_CUSTOMER, 0) + inp['pipeline'].get(d, 0)
        cum_supply += arriving
        today_dem = sum(inp['demand'][s][d] for s in segments)
        for s in segments:
            cum_dem[s] += inp['demand'][s][d]
        total_dem = sum(cum_dem.values())
        prev_dem = total_dem - today_dem
        on_time = max(0, min(today_dem, cum_supply - prev_dem))
        short = today_dem - on_time
        backlog = max(0, total_dem - cum_supply)
        backlog_units += backlog
        rows.append(dict(day=d, arrivals_comp=sum(inp['arrivals'].get(d, {}).values()),
                         built=make, reaching_customer=arriving,
                         cum_supply=cum_supply, demand=today_dem,
                         cum_demand=total_dem, on_time=on_time,
                         short=short, backlog=backlog))
    return dict(rows=rows,
                supplied=cum_supply,
                demanded=sum(cum_dem.values()),
                on_time=sum(r['on_time'] for r in rows),
                short_on_date=sum(r['short'] for r in rows),
                never_delivered=rows[-1]['backlog'],
                backlog_unit_days=backlog_units,
                built_total=sum(built.values()))


# -------------------------------------------------------------- optimiser
def optimise(inp, use=('air', 'overtime', 'alternate'), decision_day=None,
             label='plan'):
    """Time-phased LP. Chooses production, recovery and allocation together.

    Returns the plan, the KPIs, and the shadow price of every constraint,
    which is where the binding constraint and the per-day marginal value of
    one extra pack come from.
    """
    decision_day = decision_day or C.FIRST
    segs = list(inp['demand'].keys())
    days = C.HORIZON
    rec = inp['recovery']
    p = lp.problem(f'abc_{label}'.replace(' ', '_'))

    build = lp.var_dict(p, 'build', days, 0, None)
    ot = lp.var_dict(p, 'overtime', days, 0,
                     rec['overtime']['extra_per_day'] if 'overtime' in use
                     and rec['overtime']['enabled'] else 0)
    inv_c = {c: lp.var_dict(p, f'inv_{c}', days, 0, None) for c in C.COMPONENTS}
    inv_fg = lp.var_dict(p, 'inv_fg', days, 0, None)
    deliver = {s: lp.var_dict(p, f'del_{s}', days, 0, None) for s in segs}
    backlog = {s: lp.var_dict(p, f'bl_{s}', days, 0, None) for s in segs}

    air_cap = rec['air']['max_kits'] if 'air' in use and rec['air']['enabled'] else 0
    alt_cap = (rec['alternate']['max_kits']
               if 'alternate' in use and rec['alternate']['enabled']
               and rec['alternate']['qualified'] else 0)
    air = lp.var(p, 'air_kits', 0, air_cap)
    alt = lp.var(p, 'alt_kits', 0, alt_cap)
    short_t1 = {s: lp.var(p, f'tier1_short_{s}', 0, None) for s in segs}

    air_day = decision_day + rec['air']['lead_days']
    alt_day = decision_day + rec['alternate']['lead_days']

    # component balance
    for c in C.COMPONENTS:
        for i, d in enumerate(days):
            prev = inv_c[c][days[i - 1]] if i else 0
            extra = 0
            if d == air_day:
                extra += air * C.BOM[c]
            if d == alt_day:
                extra += alt * C.BOM[c]
            p += (inv_c[c][d] == prev + inp['arrivals'].get(d, {}).get(c, 0)
                  + extra - C.BOM[c] * build[d], f'comp_{c}_{d}')

    # capacity
    for d in days:
        p += (build[d] <= inp['capacity'][d] + ot[d], f'cap_{d}')

    # finished goods balance: a pack built on d reaches the customer on d+2
    for i, d in enumerate(days):
        prev = inv_fg[days[i - 1]] if i else 0
        src = days.index(d) - C.LEAD_BUILD_TO_CUSTOMER
        arriving = build[days[src]] if src >= 0 else 0
        p += (inv_fg[d] == prev + arriving + inp['pipeline'].get(d, 0)
              - lp.lpSum(deliver[s][d] for s in segs), f'fg_{d}')

    # demand balance
    for s in segs:
        for i, d in enumerate(days):
            prev = backlog[s][days[i - 1]] if i else 0
            p += (backlog[s][d] == prev + inp['demand'][s][d] - deliver[s][d],
                  f'dem_{s}_{d}')

    # tier-1 hard commitments: never relaxed quietly, only escalated
    for s in segs:
        m = C.SEGMENTS[s]['tier1_minimum']
        if m:
            p += (lp.lpSum(deliver[s][d] for d in days) + short_t1[s] >= m,
                  f'tier1_{s}')

    revenue = lp.lpSum(C.contribution(s) * deliver[s][d] for s in segs for d in days)
    delay = lp.lpSum(C.penalty_per_day(s) * backlog[s][d] for s in segs for d in days)
    cost = (air * rec['air']['premium_per_kit']
            + alt * rec['alternate']['premium_per_kit']
            + lp.lpSum(ot[d] * rec['overtime']['cost_per_pack'] for d in days))
    escal = lp.lpSum(C.ESCALATION_PENALTY * short_t1[s] for s in segs)
    p += revenue - delay - cost - escal

    if not lp.solve(p):
        return dict(status='infeasible', label=label)

    duals = lp.duals(p)
    val = lambda v: round(lp.value(v), 6)

    rows = []
    for d in days:
        rows.append(dict(day=d, built=val(build[d]), overtime=val(ot[d]),
                         fg_stock=val(inv_fg[d]),
                         **{f'deliver_{s}': val(deliver[s][d]) for s in segs},
                         **{f'backlog_{s}': val(backlog[s][d]) for s in segs},
                         marginal_value=round(duals.get(f'fg_{d}', 0.0), 2)))

    delivered = {s: sum(val(deliver[s][d]) for d in days) for s in segs}
    return dict(
        status='optimal', label=label, note=inp['note'], rows=rows,
        air_kits=val(air), alt_kits=val(alt),
        overtime_packs=sum(val(ot[d]) for d in days),
        delivered=delivered, delivered_total=sum(delivered.values()),
        demanded={s: sum(inp['demand'][s].values()) for s in segs},
        backlog_end={s: val(backlog[s][days[-1]]) for s in segs},
        backlog_unit_days={s: sum(val(backlog[s][d]) for d in days) for s in segs},
        tier1_shortfall={s: val(short_t1[s]) for s in segs},
        contribution=round(sum(C.contribution(s) * delivered[s] for s in segs), 2),
        delay_cost=round(sum(C.penalty_per_day(s) * val(backlog[s][d])
                             for s in segs for d in days), 2),
        recovery_cost=round(val(air) * rec['air']['premium_per_kit']
                            + val(alt) * rec['alternate']['premium_per_kit']
                            + sum(val(ot[d]) for d in days)
                            * rec['overtime']['cost_per_pack'], 2),
        objective=round(lp.value(p.objective), 2),
        duals=duals,
    )
