"""Scenario runs, naive allocation benchmarks and sensitivity.

Nothing here touches the shared config: every variation is made on a copy of
the inputs, so runs never leak into each other (or into other app sessions).
"""
from copy import deepcopy
import config as C
import engine
import kpis


def supply_profile(result, inp):
    """Packs reaching the customer each day under a solved plan."""
    built = {r['day']: r['built'] for r in result['rows']}
    out = {}
    rep_day = result.get('arrival_days', {}).get('reposition')
    for d in C.HORIZON:
        src = d - C.LEAD_BUILD_TO_CUSTOMER
        out[d] = built.get(src, 0) + inp['pipeline'].get(d, 0)
        if d == rep_day:
            out[d] += result.get('repo_packs', 0)
    return out


RULE_NAMES = {
    'pro_rata': 'Pro rata',
    'fcfs': 'First come, first served',
    'fixed_priority': 'Fixed priority (EV, industrial, grid)',
}


def allocate(rule, supply, demand, inp):
    """Deterministic allocation of a fixed supply profile. No optimisation.

    pro_rata        stock on hand is split in proportion to what each segment is owed
    fcfs            the oldest open order is served first, whoever placed it;
                    orders due the same day are split pro rata
    fixed_priority  EV first, then industrial, then grid, every day
    """
    E = engine.econ(inp)
    segs = list(demand.keys())
    queues = {s: [] for s in segs}          # open orders: [due_day, qty]
    delivered_by_day = {s: {} for s in segs}
    on_hand = 0.0

    def owed(s):
        return sum(q for _, q in queues[s])

    def take(s, qty):
        """Deliver qty to segment s, oldest of its own orders first."""
        left = qty
        while left > 1e-9 and queues[s]:
            due, q = queues[s][0]
            g = min(q, left)
            queues[s][0][1] -= g
            left -= g
            if queues[s][0][1] <= 1e-9:
                queues[s].pop(0)
        return qty - left

    for d in C.HORIZON:
        on_hand += supply[d]
        for s in segs:
            if demand[s][d]:
                queues[s].append([d, float(demand[s][d])])
        given = {s: 0.0 for s in segs}

        if rule == 'pro_rata':
            total = sum(owed(s) for s in segs)
            if total > 0 and on_hand > 0:
                pot = min(on_hand, total)
                shares = {s: pot * owed(s) / total for s in segs}
                for s in segs:
                    given[s] += take(s, shares[s])
        elif rule == 'fcfs':
            due_days = sorted({due for s in segs for due, _ in queues[s]})
            for due in due_days:
                if on_hand - sum(given.values()) <= 1e-9:
                    break
                open_now = {s: sum(q for dd, q in queues[s] if dd == due) for s in segs}
                need = sum(open_now.values())
                pot = min(need, on_hand - sum(given.values()))
                for s in segs:
                    if open_now[s] > 0:
                        given[s] += take(s, pot * open_now[s] / need)
        elif rule == 'fixed_priority':
            for s in ('EV', 'IND', 'GRID'):
                if s in segs:
                    given[s] += take(s, min(owed(s), on_hand - sum(given.values())))
        else:
            raise ValueError(rule)

        on_hand -= sum(given.values())
        for s in segs:
            delivered_by_day[s][d] = given[s]

    # value it exactly as the optimiser values a plan
    delivered = {s: sum(delivered_by_day[s].values()) for s in segs}
    backlog_days = 0.0
    delay = 0.0
    terminal = 0.0
    for s in segs:
        cum_dem = cum_del = 0.0
        for d in C.HORIZON:
            cum_dem += demand[s][d]
            cum_del += delivered_by_day[s][d]
            delay += E[s]['penalty'] * (cum_dem - cum_del)
        terminal += E[s]['terminal'] * (cum_dem - cum_del)
    contribution = sum(E[s]['contribution'] * delivered[s] for s in segs)
    risk = {s: kpis.segment_risk(demand[s], delivered_by_day[s], C.HORIZON,
                                 E[s]['price'], E[s]['contribution'], E[s]['lost_share'])
            for s in segs}
    return dict(rule=rule, name=RULE_NAMES[rule],
                delivered={s: round(delivered[s], 1) for s in segs},
                delivered_total=round(sum(delivered.values()), 1),
                contribution=round(contribution, 2), delay_cost=round(delay, 2),
                terminal_cost=round(terminal, 2),
                net=round(contribution - delay - terminal, 2),
                risk_total=kpis.total(risk),
                tier1_met=delivered.get('EV', 0) >= E['EV']['tier1'] - 0.5)


def benchmarks(rec, inp):
    """Every naive rule on the optimiser's own supply, recovery cost included."""
    supply = supply_profile(rec, inp)
    out = []
    for r in RULE_NAMES:
        a = allocate(r, supply, inp['demand'], inp)
        a['net_after_recovery'] = round(a['net'] - rec['recovery_cost'], 2)
        out.append(a)
    return out


COMBOS = [((), 'Do nothing'),
          (('overtime',), 'Overtime only'),
          (('reposition',), 'Reposition stock only'),
          (('alternate',), 'Alternate supplier only'),
          (('air',), 'Air freight only'),
          (('air', 'overtime'), 'Air freight + overtime'),
          (('air', 'overtime', 'alternate'), 'Air + overtime + alternate'),
          (engine.ALL_OPTIONS, 'All four')]


def option_comparison(disrupted, allowed=engine.ALL_OPTIONS):
    """Every recovery option evaluated against the SAME disrupted state."""
    out = []
    for use, label in COMBOS:
        if any(u not in allowed for u in use):
            continue
        r = engine.optimise(disrupted, use=use, label=label)
        if r['status'] != 'optimal':
            continue
        out.append(dict(option=label, delivered=r['delivered_total'],
                        air=r['air_kits'], alt=r['alt_kits'], ot=r['overtime_packs'],
                        repo=r['repo_packs'],
                        contribution=r['contribution'], delay=r['delay_cost'],
                        terminal=r['terminal_cost'],
                        recovery_cost=r['recovery_cost'], net=r['net'],
                        revenue_at_risk=r['risk_total']['revenue_at_risk'],
                        revenue_lost=r['risk_total']['revenue_lost'],
                        tier1_shortfall=sum(r['tier1_shortfall'].values()),
                        binding=binding_constraints(r)))
    return out


def binding_constraints(r, top=3):
    """Non-zero shadow prices name what is actually holding the plan back."""
    items = [(k, v) for k, v in r['duals'].items() if abs(v) > 1e-6]
    items.sort(key=lambda kv: -abs(kv[1]))
    pretty = []
    for name, pi in items[:top]:
        if name.startswith('comp_'):
            _, c, d = name.split('_')
            pretty.append(f'{c} availability day {d} (${pi:,.0f}/unit)')
        elif name.startswith('cap_'):
            pretty.append(f'build capacity day {name.split("_")[1]} (${pi:,.0f}/pack)')
        elif name.startswith('fg_'):
            pretty.append(f'packs at customer day {name.split("_")[1]} (${pi:,.0f}/pack)')
        elif name.startswith('tier1_'):
            pretty.append(f'tier-1 commitment {name.split("_")[1]}')
    return '; '.join(pretty) if pretty else 'none'


SENSITIVITY_CASES = [
    ('Air freight premium', ('recovery', 'air', 'premium_per_kit'), [140.0, 280.0, 600.0]),
    ('Alternate-source premium', ('recovery', 'alternate', 'premium_per_kit'), [250.0, 450.0, 900.0]),
    ('Alternate qualification lead', ('recovery', 'alternate', 'lead_days'), [2, 4, 9]),
    ('Repositioning cost', ('recovery', 'reposition', 'cost_per_pack'), [100.0, 160.0, 400.0]),
    ('EV delay penalty', ('segments', 'EV', 'penalty_pct_per_day'), [0.002, 0.005, 0.015]),
    ('EV contribution margin', ('segments', 'EV', 'margin'), [0.06, 0.12, 0.20]),
    ('Industrial margin', ('segments', 'IND', 'margin'), [0.08, 0.14, 0.22]),
    ('EV lost share at day 74', ('segments', 'EV', 'lost_share'), [0.0, 0.25, 0.75]),
    ('EV strategic weight ($/pack)', ('segments', 'EV', 'strategic_weight'), [0.0, 250.0, 500.0],
     ('base (none)', 'medium', 'high')),
]


def sensitivity(disrupted):
    """Low / base / high on every commercial assumption. Does the answer change?"""
    rows = []
    for case in SENSITIVITY_CASES:
        label, (group, key, field), values = case[:3]
        tags = case[3] if len(case) > 3 else ('low', 'base', 'high')
        for tag, v in zip(tags, values):
            inp = deepcopy(disrupted)
            inp[group][key][field] = v
            r = engine.optimise(inp, label=f'{key}-{field}-{tag}')
            rows.append(dict(assumption=label, case=tag, value=v,
                             air=r['air_kits'], alt=r['alt_kits'], ot=r['overtime_packs'],
                             repo=r['repo_packs'],
                             ev=r['delivered']['EV'], ind=r['delivered']['IND'],
                             grid=r['delivered']['GRID'],
                             net=r['net'], objective=r['objective']))
    return rows


def sensitivity_verdicts(rows):
    out = {}
    for a in dict.fromkeys(s['assumption'] for s in rows):
        sub = [x for x in rows if x['assumption'] == a]
        acts = {(round(x['air']), round(x['alt']), round(x['ot']), round(x['repo'])) for x in sub}
        alloc = {(round(x['ev']), round(x['ind']), round(x['grid'])) for x in sub}
        out[a] = ('actions and allocation change' if len(acts) > 1 and len(alloc) > 1 else
                  'allocation changes' if len(alloc) > 1 else
                  'actions change' if len(acts) > 1 else 'stable')
    return out
