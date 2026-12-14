"""Checks that the engine creates nothing and counts nothing twice.

Two parts:

1. Conservation checks, run on any solved ABC plan:
     components   opening + arrivals + recovery = used in packs + closing stock
     packs        packs reaching customers = delivered + closing stock
     demand       demand = delivered + still owed on the last day
     no negatives every stock, flow and backlog is >= 0
     money        net value = contribution - delay - end-of-horizon cost - recovery cost
     risk split   revenue at risk = recovered late + carried over + confirmed loss

2. A worked example small enough to check with a calculator (WORKED_EXAMPLE.md
   walks through it by hand). The generic engine solves it; every figure must
   match the hand calculation exactly.

    python validate.py
"""
import config as C
import netmodel

TOL = 1e-4


def _ok(name, a, b, detail=''):
    return (name, abs(a - b) <= TOL * max(1.0, abs(a), abs(b)),
            f'{a:,.2f} vs {b:,.2f}' + (f'  {detail}' if detail else ''))


def check_plan(r, inp):
    """Conservation checks for one solved plan from engine.optimise()."""
    out = []
    days = C.HORIZON
    ad = r['arrival_days']
    # components
    for c in C.COMPONENTS:
        arrived = sum(inp['arrivals'].get(d, {}).get(c, 0) for d in days)
        if ad['air'] in days:
            arrived += r['air_kits'] * C.BOM[c]
        if ad['alternate'] in days:
            arrived += r['alt_kits'] * C.BOM[c]
        used = sum(r['build'][d] for d in days) * C.BOM[c]
        out.append(_ok(f'{c}: arrived = used + closing', arrived, used + r['comp_close'][c]))
    # finished packs
    reach = sum(r['build'][d] for d in days if d + C.LEAD_BUILD_TO_CUSTOMER in days)
    reach += sum(inp['pipeline'].get(d, 0) for d in days)
    if ad['reposition'] in days:
        reach += r['repo_packs']
    out.append(_ok('packs: reaching customers = delivered + closing', reach,
                   r['delivered_total'] + r['fg_close']))
    # demand
    for s in r['delivered']:
        out.append(_ok(f'{s}: demand = delivered + still owed', r['demanded'][s],
                       r['delivered'][s] + r['backlog_end'][s]))
    # no negatives
    neg = [k for row in r['rows'] for k, v in row.items()
           if isinstance(v, (int, float)) and k != 'marginal_value' and v < -TOL]
    out.append(('no negative stock, flow or backlog', not neg, ', '.join(neg[:5]) or 'none'))
    # money
    out.append(_ok('net = contribution - delay - end cost - recovery', r['net'],
                   r['contribution'] - r['delay_cost'] - r['terminal_cost'] - r['recovery_cost']))
    # risk split, nothing double counted
    t = r['risk_total']
    out.append(_ok('revenue at risk = recovered late + carried + lost', t['revenue_at_risk'],
                   t['revenue_recovered_late'] + t['revenue_carried'] + t['revenue_lost']))
    out.append(('confirmed loss never exceeds revenue at risk',
                t['revenue_lost'] <= t['revenue_at_risk'] + TOL,
                f"{t['revenue_lost']:,.0f} <= {t['revenue_at_risk']:,.0f}"))
    return out


# ------------------------------------------------------------ worked example
def example_network():
    """One plant, one customer, four days. Small enough to do by hand."""
    return dict(
        first=1, last=4, escalation=50000.0, currency='USD', carry_days=2,
        nodes={'P': dict(name='Plant', type='plant'), 'A': dict(name='Customer A', type='customer')},
        materials={'X': dict(name='Component'), 'Y': dict(name='Product')},
        bom=[dict(node='P', out='Y', inp='X', qty=2)],
        lanes={'L1': dict(frm='P', to='A', material='Y', lead=1, cap=float('inf'),
                          cost=0.0, enabled=True)},
        production=[dict(node='P', material='Y', cap=3, cost=0.0)],
        opening=[dict(node='P', material='X', qty=4)],
        receipts=[dict(node='P', material='X', day=3, qty=6)],
        demand=[dict(customer='A', material='Y', day=d, qty=q, tier=2, price=100.0,
                     vcost=70.0, penalty=5.0, lost_share=0.5, weight=0.0)
                for d, q in ((2, 2), (3, 2), (4, 3))],
        options=[],
    )


# The hand calculation, step by step in WORKED_EXAMPLE.md
EXAMPLE_HAND = dict(
    delivered=5,            # 2 made on day 1 (4 X / 2), 3 made on day 3 (capacity 3)
    backlog_end=2,          # demand 7 - delivered 5
    contribution=150.0,     # 5 x (100 - 70)
    delay_cost=20.0,        # owed 2 on day 3 and 2 on day 4 = 4 unit-days x 5
    terminal_cost=40.0,     # 2 owed x (0.5 x 30 lost + 0.5 x 5 x 2 days carried)
    net=90.0,               # 150 - 20 - 40
    revenue_at_risk=400.0,  # 4 units late (2 due day 3, 2 of the 3 due day 4) x 100
    revenue_recovered_late=200.0,   # the 2 due day 3, delivered day 4
    revenue_carried=100.0,  # 1 of the 2 still owed waits
    revenue_lost=100.0,     # 1 of the 2 still owed is lost
    x_closing=0.0,          # 4 + 6 in, 5 x 2 used
)


def check_example():
    r = netmodel.solve(example_network(), use_options=[], label='worked_example')
    h = EXAMPLE_HAND
    t = r['risk_total']
    got = dict(delivered=r['delivered_total'], backlog_end=sum(r['backlog_end'].values()),
               contribution=r['contribution'], delay_cost=r['delay_cost'],
               terminal_cost=r['terminal_cost'], net=r['net'],
               revenue_at_risk=t['revenue_at_risk'],
               revenue_recovered_late=t['revenue_recovered_late'],
               revenue_carried=t['revenue_carried'], revenue_lost=t['revenue_lost'],
               x_closing=r['inventory_close']['P|X'])
    return [_ok(f'worked example: {k}', got[k], h[k]) for k in h]


def run_all_checks(plans):
    """plans: list of (label, result, inputs). Returns (all_ok, lines)."""
    lines, all_ok = [], True
    for label, r, inp in plans:
        checks = check_plan(r, inp)
        bad = [c for c in checks if not c[1]]
        all_ok &= not bad
        lines.append(f'{label:34s} {len(checks) - len(bad)}/{len(checks)} checks OK'
                     + ('' if not bad else '  FAILED: ' + '; '.join(f'{c[0]} ({c[2]})' for c in bad)))
    ex = check_example()
    bad = [c for c in ex if not c[1]]
    all_ok &= not bad
    lines.append(f'{"worked example (by hand)":34s} {len(ex) - len(bad)}/{len(ex)} figures match'
                 + ('' if not bad else '  FAILED: ' + '; '.join(f'{c[0]} ({c[2]})' for c in bad)))
    return all_ok, lines


if __name__ == '__main__':
    import engine
    base = engine.base_inputs()
    dis = engine.apply_disruption(base, 'shipment_delay', from_day=66, to_day=72)
    plans = [('baseline', engine.optimise(base, use=()), base),
             ('disrupted, no action', engine.optimise(dis, use=()), dis),
             ('disrupted, recommended', engine.optimise(dis), dis)]
    ok, lines = run_all_checks(plans)
    print('\n'.join(lines))
    for c in check_example():
        print(f"   {'OK ' if c[1] else 'BAD'} {c[0]:40s} {c[2]}")
    print('ALL OK' if ok else 'SOMETHING FAILED')
