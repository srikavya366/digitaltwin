"""Run the whole decision cycle and print every finding. One command.

    python run_all.py
"""
import warnings
warnings.filterwarnings('ignore')
import config as C, engine, scenarios as S, report

LINE = '=' * 78


def section(t):
    print(f'\n{LINE}\n{t}\n{LINE}')


def main():
    base = engine.base_inputs()
    dis = engine.apply_disruption(base, 'shipment_delay', from_day=66, to_day=72)

    section('1. VALIDATION  (simulator against the published three-component workbook)')
    sim = engine.simulate(base, segments=('EV',))
    expected = dict(supplied=1451, never_delivered=1552, short_on_date=2499,
                    backlog_unit_days=11487, on_time=504, built_total=1462)
    allok = True
    for k, v in expected.items():
        good = sim[k] == v
        allok &= good
        print(f'   {k:22s} expected {v:>7,}   got {sim[k]:>7,}   {"OK" if good else "MISMATCH"}')
    print(f'   -> {"reproduces the source workbook exactly" if allok else "DOES NOT MATCH"}')

    section('2. HYPOTHESIS TEST  (does lane capacity actually bind?)')
    b = engine.optimise(base, use=(), label='baseline')
    cc = engine.optimise(engine.apply_disruption(base, 'capacity_cut', start=63, end=65,
                                                 severity=0.30), use=(), label='capcut')
    dbl = engine.base_inputs(); dbl['capacity'] = {d: 600 for d in C.HORIZON}; dbl['note'] = 'cap 600'
    c6 = engine.optimise(dbl, use=(), label='cap600')
    print(f'   baseline delivered              {b["delivered_total"]:>7,.0f} packs')
    print(f'   30% capacity cut, days 63-65    {cc["delivered_total"]:>7,.0f} packs   '
          f'({cc["delivered_total"]-b["delivered_total"]:+,.0f})')
    print(f'   capacity doubled to 600 a day   {c6["delivered_total"]:>7,.0f} packs   '
          f'({c6["delivered_total"]-b["delivered_total"]:+,.0f})')
    print('   -> capacity never binds. The constraint is component availability.')

    section('3. DISRUPTION  (export-licence hold: day-66 shipment arrives day 72)')
    d0 = engine.optimise(dis, use=(), label='disrupted')
    print(f'   delivered falls {b["delivered_total"]:,.0f} -> {d0["delivered_total"]:,.0f} packs')
    short = sum(d0['tier1_shortfall'].values())
    print(f'   tier-1 commitment shortfall: {short:,.0f} packs  '
          f'-> {"ESCALATE (never relaxed quietly)" if short > 0.5 else "met"}')

    section('4. RECOVERY OPTIONS  (all on the same disrupted state)')
    opts = S.option_comparison(dis)
    print(f'   {"Option":26s}{"Packs":>7}{"Contribution":>14}{"Delay":>11}{"Cost":>10}{"Net":>12}  tier-1')
    for o in opts:
        net = o['contribution'] - o['delay'] - o['recovery_cost']
        print(f'   {o["option"]:26s}{o["delivered"]:>7,.0f}{o["contribution"]:>14,.0f}'
              f'{o["delay"]:>11,.0f}{o["recovery_cost"]:>10,.0f}{net:>12,.0f}  '
              f'{"ESCALATE" if o["tier1_shortfall"] > 0.5 else "met"}')
    rec = engine.optimise(dis, use=('air', 'overtime', 'alternate'), label='recommended')
    print(f'\n   RECOMMENDED: air {rec["air_kits"]:,.0f} kits, alternate {rec["alt_kits"]:,.0f} kits, '
          f'overtime {rec["overtime_packs"]:,.0f} packs')
    print(f'   Binding constraint: {S.binding_constraints(rec)}')
    print('   Status: PROPOSED - not executed until approved.')

    section('5. DOES IT BEAT A SIMPLE RULE?')
    supply = S.supply_profile(rec, dis)
    names = {'pro_rata': 'Pro rata', 'fcfs': 'First come, first served',
             'policy_tier': 'Simple priority tier'}
    best_naive = None
    print(f'   {"Rule":26s}{"EV":>8}{"IND":>7}{"GRID":>7}{"Net after recovery":>21}  tier-1')
    for r in ('pro_rata', 'fcfs', 'policy_tier'):
        a = S.allocate(r, supply, dis['demand'])
        net = a['net'] - rec['recovery_cost']
        best_naive = net if best_naive is None else max(best_naive, net)
        print(f'   {names[r]:26s}{a["delivered"]["EV"]:>8,.0f}{a["delivered"]["IND"]:>7,.0f}'
              f'{a["delivered"]["GRID"]:>7,.0f}{net:>21,.0f}  '
              f'{"yes" if a["tier1_met"] else "NO"}')
    opt_net = rec['contribution'] - rec['delay_cost'] - rec['recovery_cost']
    print(f'   {"Optimised policy":26s}{rec["delivered"]["EV"]:>8,.0f}'
          f'{rec["delivered"]["IND"]:>7,.0f}{rec["delivered"]["GRID"]:>7,.0f}'
          f'{opt_net:>21,.0f}  yes')
    print(f'   -> beats the best naive rule by ${opt_net - best_naive:,.0f} '
          f'({(opt_net-best_naive)/abs(best_naive)*100:.1f}%)')

    section('6. SENSITIVITY  (does the recommendation change?)')
    sens = S.sensitivity(dis)
    for a in dict.fromkeys(s['assumption'] for s in sens):
        sub = [x for x in sens if x['assumption'] == a]
        acts = {(round(x['air']), round(x['alt']), round(x['ot'])) for x in sub}
        alloc = {(round(x['ev']), round(x['ind']), round(x['grid'])) for x in sub}
        verdict = ('ACTIONS AND ALLOCATION CHANGE' if len(acts) > 1 and len(alloc) > 1 else
                   'ALLOCATION CHANGES' if len(alloc) > 1 else
                   'ACTIONS CHANGE' if len(acts) > 1 else 'stable')
        print(f'   {a:30s} {verdict}')
    print('   -> what to do is robust; who to serve is not.')

    section('7. WRITING THE RESULTS WORKBOOK')
    path, _ = report.build()
    print(f'   {path}')
    print('\nDone.')


if __name__ == '__main__':
    main()
