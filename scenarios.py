"""Scenario runs, naive allocation benchmarks and sensitivity."""
from copy import deepcopy
import config as C
import engine


def supply_profile(result, inp):
    """Packs reaching the customer each day under a solved plan."""
    built = {r['day']: r['built'] for r in result['rows']}
    out = {}
    for d in C.HORIZON:
        src = d - C.LEAD_BUILD_TO_CUSTOMER
        out[d] = built.get(src, 0) + inp['pipeline'].get(d, 0)
    return out


def allocate(rule, supply, demand):
    """Deterministic allocation of a fixed supply profile. No optimisation."""
    segs = list(demand.keys())
    owed = {s: 0.0 for s in segs}
    delivered = {s: 0.0 for s in segs}
    backlog_days = {s: 0.0 for s in segs}
    on_hand = 0.0
    for d in C.HORIZON:
        on_hand += supply[d]
        for s in segs:
            owed[s] += demand[s][d]

        if rule == 'pro_rata':
            total = sum(owed.values())
            if total > 0 and on_hand > 0:
                give = min(on_hand, total)
                for s in segs:
                    q = give * owed[s] / total
                    owed[s] -= q; delivered[s] += q
                on_hand -= give
        elif rule == 'fcfs':
            # serve whoever is owed longest first; ties by segment order
            for s in sorted(segs, key=lambda x: -owed[x]):
                q = min(on_hand, owed[s])
                owed[s] -= q; delivered[s] += q; on_hand -= q
        elif rule == 'policy_tier':
            order = sorted(segs, key=lambda x: -C.SEGMENTS[x]['penalty_pct_per_day'])
            for s in order:
                q = min(on_hand, owed[s])
                owed[s] -= q; delivered[s] += q; on_hand -= q
        else:
            raise ValueError(rule)

        for s in segs:
            backlog_days[s] += owed[s]

    contribution = sum(C.contribution(s) * delivered[s] for s in segs)
    delay = sum(C.penalty_per_day(s) * backlog_days[s] for s in segs)
    return dict(rule=rule, delivered={s: round(delivered[s], 1) for s in segs},
                delivered_total=round(sum(delivered.values()), 1),
                contribution=round(contribution, 2), delay_cost=round(delay, 2),
                net=round(contribution - delay, 2),
                tier1_met=delivered['EV'] >= C.SEGMENTS['EV']['tier1_minimum'])


def option_comparison(disrupted):
    """Every recovery option evaluated against the SAME disrupted state."""
    combos = [((), 'Do nothing'),
              (('overtime',), 'Overtime only'),
              (('alternate',), 'Alternate supplier only'),
              (('air',), 'Air freight only'),
              (('air', 'overtime'), 'Air freight + overtime'),
              (('air', 'overtime', 'alternate'), 'All three')]
    out = []
    for use, label in combos:
        r = engine.optimise(disrupted, use=use, label=label)
        if r['status'] != 'optimal':
            continue
        out.append(dict(option=label, delivered=r['delivered_total'],
                        air=r['air_kits'], alt=r['alt_kits'], ot=r['overtime_packs'],
                        contribution=r['contribution'], delay=r['delay_cost'],
                        recovery_cost=r['recovery_cost'], objective=r['objective'],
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


def sensitivity(disrupted):
    """Low / base / high on every commercial assumption. Does the answer change?"""
    cases = [
        ('Air freight premium', 'air_premium', [140.0, 280.0, 600.0]),
        ('Alternate-source premium', 'alt_premium', [250.0, 450.0, 900.0]),
        ('EV delay penalty', 'ev_penalty', [0.002, 0.005, 0.015]),
        ('EV contribution margin', 'ev_margin', [0.06, 0.12, 0.20]),
        ('Industrial margin', 'ind_margin', [0.08, 0.14, 0.22]),
        ('Alternate qualification lead', 'alt_lead', [2, 4, 9]),
    ]
    rows = []
    for label, key, values in cases:
        for tag, v in zip(('low', 'base', 'high'), values):
            inp = deepcopy(disrupted)
            saved = {}
            if key == 'air_premium':
                inp['recovery']['air']['premium_per_kit'] = v
            elif key == 'alt_premium':
                inp['recovery']['alternate']['premium_per_kit'] = v
            elif key == 'alt_lead':
                inp['recovery']['alternate']['lead_days'] = v
            elif key == 'ev_penalty':
                saved['EV'] = C.SEGMENTS['EV']['penalty_pct_per_day']
                C.SEGMENTS['EV']['penalty_pct_per_day'] = v
            elif key == 'ev_margin':
                saved['EV'] = C.SEGMENTS['EV']['margin']
                C.SEGMENTS['EV']['margin'] = v
            elif key == 'ind_margin':
                saved['IND'] = C.SEGMENTS['IND']['margin']
                C.SEGMENTS['IND']['margin'] = v

            r = engine.optimise(inp, use=('air', 'overtime', 'alternate'),
                                label=f'{key}-{tag}')
            if key == 'ev_penalty':
                C.SEGMENTS['EV']['penalty_pct_per_day'] = saved['EV']
            elif key == 'ev_margin':
                C.SEGMENTS['EV']['margin'] = saved['EV']
            elif key == 'ind_margin':
                C.SEGMENTS['IND']['margin'] = saved['IND']

            rows.append(dict(assumption=label, case=tag, value=v,
                             air=r['air_kits'], alt=r['alt_kits'], ot=r['overtime_packs'],
                             ev=r['delivered']['EV'], ind=r['delivered']['IND'],
                             grid=r['delivered']['GRID'],
                             objective=r['objective']))
    return rows
