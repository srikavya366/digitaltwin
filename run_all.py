"""Run the whole decision cycle and print every finding. One command.

    python run_all.py
"""
import warnings
warnings.filterwarnings('ignore')
import config as C, engine, scenarios as S, report, validate

LINE = '=' * 78
usd = lambda x: f"-${-x:,.0f}" if x < 0 else f"${x:,.0f}"


def section(t):
    print(f'\n{LINE}\n{t}\n{LINE}')


def main():
    base = engine.base_inputs()
    dis = engine.apply_disruption(base, 'shipment_delay', from_day=66, to_day=72)

    section('1. VALIDATION')
    print('   a) simulator against the published three-component workbook')
    sim = engine.simulate(base, segments=('EV',))
    expected = dict(supplied=1451, never_delivered=1552, short_on_date=2499,
                    backlog_unit_days=11487, on_time=504, built_total=1462)
    allok = True
    for k, v in expected.items():
        good = sim[k] == v
        allok &= good
        print(f'      {k:22s} expected {v:>7,}   got {sim[k]:>7,}   {"OK" if good else "MISMATCH"}')
    print(f'      -> {"reproduces the source workbook exactly" if allok else "DOES NOT MATCH"}')

    b = engine.optimise(base, use=(), label='baseline')
    d0 = engine.optimise(dis, use=(), label='disrupted')
    rec = engine.optimise(dis, label='recommended')
    print('   b) conservation checks and the hand-worked example (WORKED_EXAMPLE.md)')
    ok, lines = validate.run_all_checks([('baseline', b, base), ('disrupted, no action', d0, dis),
                                         ('disrupted, recommended', rec, dis)])
    for l in lines:
        print('      ' + l)
    print(f'      -> {"nothing created, nothing double counted" if ok else "A CHECK FAILED"}')

    section('2. HYPOTHESIS TEST  (does capacity bind?)')
    cc = engine.optimise(engine.apply_disruption(base, 'capacity_cut', start=63, end=65,
                                                 severity=0.30), use=(), label='capcut')
    dbl = engine.base_inputs(); dbl['capacity'] = {d: 600 for d in C.HORIZON}; dbl['note'] = 'cap 600'
    c6 = engine.optimise(dbl, use=(), label='cap600')
    print(f'   baseline delivered              {b["delivered_total"]:>7,.0f} packs')
    print(f'   30% capacity cut, days 63-65    {cc["delivered_total"]:>7,.0f} packs   '
          f'({cc["delivered_total"]-b["delivered_total"]:+,.0f})')
    print(f'   capacity doubled to 600 a day   {c6["delivered_total"]:>7,.0f} packs   '
          f'({c6["delivered_total"]-b["delivered_total"]:+,.0f}),  net value '
          f'{usd(c6["net"] - b["net"])} better')
    print(f'   capacity binds on days          {", ".join(map(str, b["capacity_binding_days"]))}')
    print('   -> capacity never limits VOLUME: the material does. But when the day-66')
    print('      shipment lands, the 294 cap binds for a few days and delays packs, which')
    print('      costs penalties. Capacity is a timing constraint, not a volume one.')

    section('3. DISRUPTION  (export-licence hold: day-66 shipment arrives day 72)')
    print(f'   structural shortfall first: {b["delivered_total"]:,.0f} of '
          f'{sum(b["demanded"].values()):,.0f} demanded can be delivered '
          f'({b["delivered_total"]/sum(b["demanded"].values()):.0%}) before anything goes wrong')
    print(f'   delivered falls {b["delivered_total"]:,.0f} -> {d0["delivered_total"]:,.0f} packs')
    short = sum(d0['tier1_shortfall'].values())
    print(f'   tier-1 commitment shortfall: {short:,.0f} packs  '
          f'-> {"ESCALATE (never relaxed quietly)" if short > 0.5 else "met"}')

    section('4. RECOVERY OPTIONS  (all on the same disrupted state)')
    opts = S.option_comparison(dis)
    print(f'   {"Option":28s}{"Packs":>7}{"Recovery":>11}{"Conf. loss":>13}{"Net":>14}  tier-1')
    for o in opts:
        print(f'   {o["option"]:28s}{o["delivered"]:>7,.0f}{o["recovery_cost"]:>11,.0f}'
              f'{o["revenue_lost"]:>13,.0f}{o["net"]:>14,.0f}  '
              f'{"ESCALATE" if o["tier1_shortfall"] > 0.5 else "met"}')
    print(f'\n   RECOMMENDED: air {rec["air_kits"]:,.0f} kits, alternate {rec["alt_kits"]:,.0f} kits, '
          f'reposition {rec["repo_packs"]:,.0f} packs, overtime {rec["overtime_packs"]:,.0f} packs')
    print(f'   Binding constraint: {S.binding_constraints(rec)}')
    bb = engine.optimise(base, label='baseline_best')
    print(f'   Disruption cost after recovery (vs best undisrupted plan): {usd(bb["net"] - rec["net"])}')
    print('   Status: PROPOSED - not executed until approved.')

    section('5. DOES IT BEAT A SIMPLE RULE?  (same supply, valued the same way)')
    bench = S.benchmarks(rec, dis)
    print(f'   {"Rule":40s}{"EV":>7}{"IND":>6}{"GRID":>6}{"Net after recovery":>21}  tier-1')
    for a in bench:
        print(f'   {a["name"]:40s}{a["delivered"]["EV"]:>7,.0f}{a["delivered"]["IND"]:>6,.0f}'
              f'{a["delivered"]["GRID"]:>6,.0f}{a["net_after_recovery"]:>21,.0f}  '
              f'{"yes" if a["tier1_met"] else "NO"}')
    print(f'   {"Optimised policy":40s}{rec["delivered"]["EV"]:>7,.0f}'
          f'{rec["delivered"]["IND"]:>6,.0f}{rec["delivered"]["GRID"]:>6,.0f}'
          f'{rec["net"]:>21,.0f}  yes')
    best = max(bench, key=lambda r: r['net_after_recovery'])
    print(f'   -> beats the best simple rule ({best["name"]}) by '
          f'{usd(rec["net"] - best["net_after_recovery"])}')
    print('   -> but read section 7: who gets served depends on assumed margins and penalties.')

    section('6. REVENUE AT RISK vs CONFIRMED LOSS  (recommended plan)')
    print(f'   {"Segment":8s}{"Packs at risk":>15}{"Recov. late":>13}{"Carried":>10}{"Lost":>8}'
          f'{"Rev. at risk":>15}{"Conf. loss":>13}')
    for s, r in list(rec['risk'].items()) + [('Total', rec['risk_total'])]:
        print(f'   {s:8s}{r["units_at_risk"]:>15,.0f}{r["recovered_late"]:>13,.0f}'
              f'{r["units_carried"]:>10,.0f}{r["units_lost"]:>8,.0f}'
              f'{r["revenue_at_risk"]:>15,.0f}{r["revenue_lost"]:>13,.0f}')
    print(f'   without recovery: revenue at risk {usd(d0["risk_total"]["revenue_at_risk"])}, '
          f'confirmed loss {usd(d0["risk_total"]["revenue_lost"])}')

    section('7. SENSITIVITY  (does the recommendation change?)')
    sens = S.sensitivity(dis)
    for a, v in S.sensitivity_verdicts(sens).items():
        print(f'   {a:34s} {v.upper() if v != "stable" else v}')
    print('   -> what to do is robust; who to serve is not.')

    section('8. WRITING THE RESULTS WORKBOOK')
    path, _ = report.build()
    print(f'   {path}')
    print('\nDone.')


if __name__ == '__main__':
    main()
