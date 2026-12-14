"""Runs every scenario and writes the inspectable results workbook."""
import os, warnings, datetime
warnings.filterwarnings('ignore')
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
import config as C, engine, scenarios as S, validate

A = lambda **k: Font(name='Arial', size=10, **k)
BLACK, BOLD, SUB = A(), A(bold=True), Font(name='Arial', size=10, italic=True, color='555555')
TITLE = Font(name='Arial', size=13, bold=True)
HDR = Font(name='Arial', size=10, bold=True, color='FFFFFF')
HDRF = PatternFill('solid', fgColor='2F4F4F')
HI = PatternFill('solid', fgColor='FCE4D6')
OK = PatternFill('solid', fgColor='E2EFDA')
th = Side(style='thin', color='BFBFBF'); BOX = Border(left=th, right=th, top=th, bottom=th)
INT, USD, PCT = '#,##0', '$#,##0', '0.0%'


def head(ws, row, labels, widths=None, start=1):
    for j, l in enumerate(labels, start=start):
        c = ws.cell(row=row, column=j, value=l)
        c.font, c.fill, c.border = HDR, HDRF, BOX
        c.alignment = Alignment(horizontal='center', wrap_text=True)
    ws.row_dimensions[row].height = 40
    if widths:
        for j, w in enumerate(widths, start=1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(j)].width = w


def put(ws, r, vals, fmts=None, bold=False, fill=None):
    for j, v in enumerate(vals, start=1):
        c = ws.cell(row=r, column=j, value=v)
        c.font = BOLD if bold else BLACK
        c.border = BOX
        if fill: c.fill = fill
        if fmts and j <= len(fmts) and fmts[j-1]:
            c.number_format = fmts[j-1]


def build():
    base = engine.base_inputs()
    dis = engine.apply_disruption(base, 'shipment_delay', from_day=66, to_day=72)
    sim = engine.simulate(base, segments=('EV',))
    b = engine.optimise(base, use=(), label='baseline')
    d0 = engine.optimise(dis, use=(), label='disrupted')
    rec = engine.optimise(dis, label='recommended')
    best_base = engine.optimise(base, label='baseline_best')
    capcut = engine.optimise(engine.apply_disruption(base, 'capacity_cut', start=63, end=65,
                                                     severity=0.30), use=(), label='capcut')
    dbl = engine.base_inputs(); dbl['capacity'] = {d: 600 for d in C.HORIZON}; dbl['note'] = 'cap 600'
    cap600 = engine.optimise(dbl, use=(), label='cap600')
    options = S.option_comparison(dis)
    bench = S.benchmarks(rec, dis)
    sens = S.sensitivity(dis)
    verdicts = S.sensitivity_verdicts(sens)
    checks_ok, check_lines = validate.run_all_checks(
        [('baseline', b, base), ('disrupted, no action', d0, dis), ('disrupted, recommended', rec, dis)])
    example = validate.check_example()

    _results = dict(sim=sim, baseline=b, disrupted=d0, recommended=rec,
                    capcut=capcut, cap600=cap600, options=options, bench=bench)
    wb = openpyxl.Workbook()

    # ---------------------------------------------------------- Read me
    ws = wb.active; ws.title = 'Read me'
    ws.column_dimensions['A'].width = 112
    lines = [
        ('ABC Components digital twin - results', TITLE),
        ('Team 13 | IIM Udaipur GSCM 2026-27 | Industry partner: Infosys | generated '
         + datetime.date.today().isoformat(), SUB), ('', None),
        ('WHAT THIS IS', BOLD),
        ('Output of the decision cycle running end to end: baseline, one disruption, eight recovery option sets', BLACK),
        ('compared on the same disrupted state, allocation against three simple rules, revenue at risk kept apart', BLACK),
        ('from confirmed loss, and low/base/high sensitivity.', BLACK),
        ('The engine is a time-phased linear program (Python + PuLP + HiGHS). This workbook is its output;', BLACK),
        ('the inputs workbook holds the editable model.', BLACK), ('', None),
        ('VALIDATION', BOLD),
        (f"The deterministic simulator reproduces the published three-component workbook exactly: "
         f"{sim['supplied']:,} supplied, {sim['never_delivered']:,} never delivered, "
         f"{sim['short_on_date']:,} short on date, {sim['backlog_unit_days']:,} backlog unit-days.", BLACK),
        ('The optimiser and the simulator are independent code paths and agree on the baseline.', BLACK),
        ('Conservation checks and a hand-worked example: ' + ('all pass' if checks_ok else 'A CHECK FAILED')
         + ' (Validation sheet).', BLACK), ('', None),
        ('THE FINDINGS', BOLD),
        (f"1. The network is structurally short: {b['delivered_total']:,.0f} of {sum(b['demanded'].values()):,.0f} "
         f"demanded can be delivered before anything goes wrong.", BLACK),
        ('2. Capacity never limits volume: doubling it to 600 a day changes delivered packs by zero. It does', BLACK),
        (f"   bind on timing (days {', '.join(map(str, b['capacity_binding_days']))}), when a shipment lands faster "
         f"than the plant can build it.", BLACK),
        ('3. The binding constraint is component availability, set by shipments already at sea.', BLACK),
        ('4. What to do is robust: every recovery action pays across the tested cost ranges.', BLACK),
        ('5. Who to serve is not robust: the allocation flips on margins, the EV delay penalty and the', BLACK),
        ('   strategic weight. Those values need the Industry Partner and the governance owners.', BLACK), ('', None),
        ('HOW TO READ IT', BOLD),
        ('Decision: the recommendation, its binding constraint, and the approval row.', BLACK),
        ('Options: every recovery option on the same disrupted state. Benchmarks: policy against three simple rules.', BLACK),
        ('Money at risk: revenue at risk split into recovered late, carried over and confirmed loss.', BLACK),
        ('Sensitivity: whether the recommendation changes. Marginal value: what one more pack is worth, by day.', BLACK),
        ('Day plan: the time-phased plan. Approval log: the audit trail. Assumptions: every number and its source.', BLACK),
        ('Validation: conservation checks on every plan, and the worked example in WORKED_EXAMPLE.md.', BLACK),
    ]
    for i, (t, f) in enumerate(lines, start=1):
        c = ws.cell(row=i, column=1, value=t)
        if f: c.font = f

    # ---------------------------------------------------------- Decision
    ws = wb.create_sheet('Decision')
    for col, w in zip('ABCDEF', (46, 18, 18, 18, 18, 46)):
        ws.column_dimensions[col].width = w
    ws['A1'] = 'Recommendation'; ws['A1'].font = TITLE
    ws['A2'] = ('Scenario: export-licence hold on the day-66 shipment, arriving day 72 instead. '
                'All options evaluated against this same disrupted state.'); ws['A2'].font = SUB
    head(ws, 4, ['Measure', 'Baseline', 'Disrupted', 'Recommended', 'vs disrupted', 'Note'])
    best = max(bench, key=lambda x: x['net_after_recovery'])
    rows = [
        ('Packs delivered', b['delivered_total'], d0['delivered_total'], rec['delivered_total'],
         '=D6-C6', INT, 'Recovery adds supply the baseline never had.'),
        ('Contribution', b['contribution'], d0['contribution'], rec['contribution'], '=D7-C7', USD, ''),
        ('Delay penalties', b['delay_cost'], d0['delay_cost'], rec['delay_cost'], '=D8-C8', USD, 'Lower is better.'),
        ('End-of-horizon cost', b['terminal_cost'], d0['terminal_cost'], rec['terminal_cost'], '=D9-C9', USD,
         'Packs still owed on day 74: lost share x contribution + the rest x 8 more days of penalty.'),
        ('Recovery cost', 0, 0, rec['recovery_cost'], '=D10-C10', USD,
         'Air freight, alternate source, repositioning, overtime.'),
        ('Net value', '=B7-B8-B9-B10', '=C7-C8-C9-C10', '=D7-D8-D9-D10', '=D11-C11', USD,
         'Money only. The strategic weight is excluded.'),
        ('Tier-1 shortfall (packs)', sum(b['tier1_shortfall'].values()), sum(d0['tier1_shortfall'].values()),
         sum(rec['tier1_shortfall'].values()), '=D12-C12', INT, 'Above zero means escalate, never relax quietly.'),
        ('Revenue at risk', b['risk_total']['revenue_at_risk'], d0['risk_total']['revenue_at_risk'],
         rec['risk_total']['revenue_at_risk'], '=D13-C13', USD, 'Packs not delivered on their due date, at price. Exposure.'),
        ('Confirmed revenue loss', b['risk_total']['revenue_lost'], d0['risk_total']['revenue_lost'],
         rec['risk_total']['revenue_lost'], '=D14-C14', USD, 'Packs still owed on day 74 that the customer will not wait for.'),
    ]
    r = 6
    for lab, v1, v2, v3, dlt, fmt, note in rows:
        put(ws, r, [lab, v1, v2, v3, dlt, note], [None, fmt, fmt, fmt, fmt, None])
        r += 1
    ws['A16'] = 'Recommended actions'; ws['A16'].font = BOLD
    head(ws, 17, ['Action', 'Quantity', 'Unit cost', 'Total cost', 'Arrives', 'Why'])
    ad = rec['arrival_days']
    acts = [
        ('Air-freight components (cargo aircraft, DG Class 9)', rec['air_kits'],
         C.RECOVERY['air']['premium_per_kit'], '=B18*C18', ad['air'],
         'Restores material early enough to be built and delivered inside the horizon.'),
        ('Qualified alternate supplier', rec['alt_kits'], C.RECOVERY['alternate']['premium_per_kit'],
         '=B19*C19', ad['alternate'],
         'Adds kits the held shipment cannot supply. Requires qualification status to hold.'),
        ('Reposition packs from second DC', rec['repo_packs'], C.RECOVERY['reposition']['cost_per_pack'],
         '=B20*C20', f"at customers day {ad['reposition']}",
         'Finished packs, so no build time. Draws down another region\'s buffer: Sales must agree.'),
        ('Overtime at ABC', rec['overtime_packs'], C.RECOVERY['overtime']['cost_per_pack'],
         '=B21*C21', 'immediate',
         'Pays only on the days capacity binds, once material lands early.'),
    ]
    r = 18
    for a in acts:
        put(ws, r, list(a), [None, INT, USD, USD, None, None]); r += 1
    put(ws, 22, ['Total recovery cost', '', '', '=SUM(D18:D21)', '', ''], [None, None, None, USD], bold=True)
    ws['A24'] = 'Binding constraint'; ws['A24'].font = BOLD
    ws['B24'] = S.binding_constraints(rec); ws['B24'].font = BLACK
    ws['A25'] = 'Disruption cost after recovery'; ws['A25'].font = BOLD
    ws['B25'] = round(best_base['net'] - rec['net'], 2); ws['B25'].number_format = USD
    ws['C25'] = 'net value of the best undisrupted plan less the recommended plan'; ws['C25'].font = SUB
    ws['A26'] = 'Beats the best simple rule by'; ws['A26'].font = BOLD
    ws['B26'] = round(rec['net'] - best['net_after_recovery'], 2); ws['B26'].number_format = USD
    ws['B26'].font = BOLD; ws['B26'].fill = OK
    ws['C26'] = f"best simple rule: {best['name']}"; ws['C26'].font = SUB
    ws['A28'] = ('Status: PROPOSED. This action is not executed until an approver signs the row on the '
                 'Approval log sheet.'); ws['A28'].font = BOLD; ws['A28'].fill = HI

    # ---------------------------------------------------------- Options
    ws = wb.create_sheet('Options')
    ws['A1'] = 'Recovery options, all on the same disrupted state'; ws['A1'].font = TITLE
    head(ws, 3, ['Option', 'Packs delivered', 'Air kits', 'Alt kits', 'Repositioned packs',
                 'Overtime packs', 'Contribution', 'Delay penalties', 'End-of-horizon cost',
                 'Recovery cost', 'Net value', 'Confirmed revenue loss', 'Tier-1 shortfall',
                 'Binding constraint'],
         [28, 12, 10, 10, 13, 12, 14, 13, 14, 13, 14, 14, 12, 60])
    r = 4
    for o in options:
        put(ws, r, [o['option'], o['delivered'], o['air'], o['alt'], o['repo'], o['ot'],
                    o['contribution'], o['delay'], o['terminal'], o['recovery_cost'],
                    f'=G{r}-H{r}-I{r}-J{r}', o['revenue_lost'], o['tier1_shortfall'], o['binding']],
            [None, INT, INT, INT, INT, INT, USD, USD, USD, USD, USD, USD, INT, None],
            fill=HI if o['tier1_shortfall'] > 0.5 else None)
        r += 1
    ws.cell(row=r+1, column=1, value='Shaded rows fail the tier-1 commitment and would be escalated, not chosen.').font = SUB

    # ---------------------------------------------------------- Benchmarks
    ws = wb.create_sheet('Benchmarks')
    ws['A1'] = 'Does the optimised policy beat a simple rule?'; ws['A1'].font = TITLE
    ws['A2'] = ('Same disrupted state, same recovery actions, same supply profile. '
                'Only the allocation rule differs.'); ws['A2'].font = SUB
    head(ws, 4, ['Allocation rule', 'EV', 'Industrial', 'Grid storage', 'Contribution',
                 'Delay penalties', 'End-of-horizon cost', 'Net after recovery cost', 'Tier-1 met'],
         [38, 12, 12, 13, 14, 14, 15, 20, 11])
    r = 5
    for a in bench:
        put(ws, r, [a['name'], a['delivered']['EV'], a['delivered']['IND'],
                    a['delivered']['GRID'], a['contribution'], a['delay_cost'], a['terminal_cost'],
                    f'=E{r}-F{r}-G{r}-{rec["recovery_cost"]}', 'yes' if a['tier1_met'] else 'NO'],
            [None, INT, INT, INT, USD, USD, USD, USD, None]); r += 1
    put(ws, r, ['Optimised policy', rec['delivered']['EV'], rec['delivered']['IND'],
                rec['delivered']['GRID'], rec['contribution'], rec['delay_cost'], rec['terminal_cost'],
                f'=E{r}-F{r}-G{r}-{rec["recovery_cost"]}', 'yes'],
        [None, INT, INT, INT, USD, USD, USD, USD, None], bold=True, fill=OK)
    notes = [
        'Pro rata: stock on hand is split in proportion to what each segment is owed.',
        'First come, first served: the oldest open order is served first, whoever placed it.',
        'Fixed priority: EV first, then industrial, then grid, every day.',
        'Every rule is valued exactly as the optimiser values its own plan.',
        'Who the optimiser serves depends on the assumed margins and penalties: see Sensitivity.',
    ]
    for i, t in enumerate(notes):
        ws.cell(row=r + 2 + i, column=1, value=t).font = SUB

    # ---------------------------------------------------------- Sensitivity
    ws = wb.create_sheet('Sensitivity')
    ws['A1'] = 'Low, base and high: does the recommendation change?'; ws['A1'].font = TITLE
    head(ws, 3, ['Assumption', 'Case', 'Value', 'Air kits', 'Alt kits', 'Repositioned',
                 'Overtime', 'EV', 'Industrial', 'Grid', 'Net value'],
         [32, 12, 10, 10, 10, 12, 10, 9, 11, 9, 15])
    r = 4
    prev = None
    for s in sens:
        changed = prev and prev != s['assumption']
        put(ws, r, [s['assumption'], s['case'], s['value'], s['air'], s['alt'], s['repo'], s['ot'],
                    s['ev'], s['ind'], s['grid'], s['net']],
            [None, None, None, INT, INT, INT, INT, INT, INT, INT, USD])
        prev = s['assumption']; r += 1
    r += 1
    ws.cell(row=r, column=1, value='What changes').font = BOLD; r += 1
    for a, verdict in verdicts.items():
        if verdict == 'stable':
            verdict = 'no change - recommendation stable'
        ws.cell(row=r, column=1, value=a).font = BLACK
        c = ws.cell(row=r, column=2, value=verdict); c.font = BLACK
        if 'no change' not in verdict: c.fill = HI
        r += 1

    # ---------------------------------------------------------- Day plan
    ws = wb.create_sheet('Day plan')
    ws['A1'] = 'The recommended plan, day by day'; ws['A1'].font = TITLE
    head(ws, 3, ['Day', 'Packs built', 'Overtime packs', 'Finished stock',
                 'Deliver EV', 'Deliver industrial', 'Deliver grid',
                 'Backlog EV', 'Backlog industrial', 'Backlog grid',
                 'Marginal value of one more pack'],
         [7, 12, 13, 13, 11, 15, 12, 12, 16, 12, 18])
    r = 4
    for row in rec['rows']:
        put(ws, r, [row['day'], row['built'], row['overtime'], row['fg_stock'],
                    row['deliver_EV'], row['deliver_IND'], row['deliver_GRID'],
                    row['backlog_EV'], row['backlog_IND'], row['backlog_GRID'],
                    row['marginal_value']],
            [INT] * 10 + [USD]); r += 1
    ws.cell(row=r+1, column=1, value=(
        'Marginal value is the shadow price on the finished-goods balance: what the plan would gain '
        'from one more pack available that day. It is the ceiling on what to pay to expedite one unit.')).font = SUB

    # ---------------------------------------------------------- Approval log
    ws = wb.create_sheet('Approval log')
    for col, w in zip('ABCDEFGHI', (12, 18, 30, 14, 14, 13, 16, 18, 40)):
        ws.column_dimensions[col].width = w
    ws['A1'] = 'Approval and override trail'; ws['A1'].font = TITLE
    ws['A2'] = ('Append-only. Nothing is executed until a row here is signed. An override records what was '
                'recommended, what was done instead, and why. The app keeps the live record in an append-only '
                'SQLite database with a copy of the inputs behind every decision.'); ws['A2'].font = SUB
    head(ws, 4, ['Rec ID', 'Scenario', 'Proposed action', 'Cost', 'Binding constraint',
                 'Status', 'Approver', 'Timestamp', 'Override reason and expected impact'])
    put(ws, 5, ['REC-001', 'Day-66 licence hold',
                f"Air {rec['air_kits']:.0f} kits, alternate {rec['alt_kits']:.0f} kits, "
                f"reposition {rec['repo_packs']:.0f} packs, overtime {rec['overtime_packs']:.0f} packs",
                rec['recovery_cost'], 'Component availability', 'PROPOSED', '', '', ''],
        [None, None, None, USD], fill=HI)
    for rr in range(6, 14):
        for cc in range(1, 10):
            ws.cell(row=rr, column=cc).border = BOX

    # ---------------------------------------------------------- Money at risk
    ws = wb.create_sheet('Money at risk')
    ws['A1'] = 'Revenue at risk, kept apart from confirmed loss'; ws['A1'].font = TITLE
    ws['A2'] = ('Packs at risk = not delivered on their due date (oldest order first, each counted once). '
                'They split into recovered late + carried over + lost, so nothing is counted twice.')
    ws['A2'].font = SUB
    labels = ['Plan', 'Segment', 'Packs at risk', 'Recovered late', 'Carried over', 'Lost',
              'Revenue at risk', 'Recovered late ($)', 'Carried over ($)', 'Confirmed revenue loss',
              'Contribution lost', 'Check: split adds up']
    head(ws, 4, labels, [24, 10, 12, 12, 12, 9, 15, 15, 15, 16, 15, 14])
    r = 5
    for plan_name, res in (('Disrupted, no action', d0), ('Recommended', rec)):
        for seg, x in list(res['risk'].items()) + [('Total', res['risk_total'])]:
            put(ws, r, [plan_name, seg, x['units_at_risk'], x['recovered_late'], x['units_carried'],
                        x['units_lost'], x['revenue_at_risk'], x['revenue_recovered_late'],
                        x['revenue_carried'], x['revenue_lost'], x['contribution_lost'],
                        f'=IF(ABS(G{r}-H{r}-I{r}-J{r})<1,"OK","CHECK")'],
                [None, None, INT, INT, INT, INT, USD, USD, USD, USD, USD, None],
                bold=(seg == 'Total'))
            r += 1
        r += 1

    # ---------------------------------------------------------- Validation
    ws = wb.create_sheet('Validation')
    ws.column_dimensions['A'].width = 48; ws.column_dimensions['B'].width = 12
    ws.column_dimensions['C'].width = 40
    ws['A1'] = 'Validation: nothing created, nothing double counted'; ws['A1'].font = TITLE
    ws['A2'] = ('Conservation checks on every plan, then the worked example from WORKED_EXAMPLE.md: '
                'the engine must match the hand calculation exactly.'); ws['A2'].font = SUB
    head(ws, 4, ['Check', 'Result', 'Detail'])
    r = 5
    for plan_name, res, inp in (('Baseline', b, base), ('Disrupted, no action', d0, dis),
                                ('Disrupted, recommended', rec, dis)):
        ws.cell(row=r, column=1, value=plan_name).font = BOLD; r += 1
        for name, good, detail in validate.check_plan(res, inp):
            put(ws, r, [name, 'OK' if good else 'FAILED', detail], fill=OK if good else HI); r += 1
    ws.cell(row=r, column=1, value='Worked example (hand calculation vs engine)').font = BOLD; r += 1
    for name, good, detail in example:
        put(ws, r, [name.replace('worked example: ', ''), 'OK' if good else 'FAILED', detail],
            fill=OK if good else HI); r += 1

    # ---------------------------------------------------------- Assumptions
    ws = wb.create_sheet('Assumptions')
    for col, w in zip('ABCDEF', (34, 12, 12, 12, 10, 74)):
        ws.column_dimensions[col].width = w
    ws['A1'] = 'Assumptions register'; ws['A1'].font = TITLE
    ws['A2'] = ('Source-dataset values are unchanged. Every other number is a labelled team assumption '
                'with a rationale and a tested range.'); ws['A2'].font = SUB
    head(ws, 4, ['Parameter', 'Base', 'Low', 'High', 'Unit', 'Source or rationale'])
    reg = [
        ('Network, BOM, capacity, lead times, demand, opening stock', '-', '-', '-', '-',
         'Source: Moetz, Quetschlich & Otto (2020), Mendeley Data, CC BY 4.0, doi.org/10.17632/pr3sdy5vp3.1. Unchanged.'),
        ('Period unit', 1, 1, 1, 'day',
         'Team: 20-day component transit sits inside the normal 20-45 day range for major ocean lanes.'),
        ('Pack size', C.PACK_KWH, 50, 75, 'kWh', 'Team: mid-size BEV pack.'),
        ('EV price', C.SEGMENTS['EV']['price_per_kwh'], 97, 145, '$/kWh',
         'BNEF 2026 Battery Price Survey, 2 Dec 2026: BEV packs $104/kWh.'),
        ('Industrial price', C.SEGMENTS['IND']['price_per_kwh'], 108, 130, '$/kWh',
         'BNEF 2026: all-segment volume-weighted average $117/kWh.'),
        ('Grid storage price', C.SEGMENTS['GRID']['price_per_kwh'], 70, 95, '$/kWh',
         'BNEF 2026: stationary storage racks $89/kWh.'),
        ('EV contribution margin', C.SEGMENTS['EV']['margin'], 0.06, 0.20, '% price',
         'Team: thin Tier-1 margin. Tested across the range; the allocation flips on it.'),
        ('Industrial margin', C.SEGMENTS['IND']['margin'], 0.08, 0.22, '% price',
         'Team. Tested; the allocation flips on it.'),
        ('EV delay penalty', C.SEGMENTS['EV']['penalty_pct_per_day'], 0.002, 0.015, '% price/day',
         'Team, illustrative. Weak public evidence, so tested hard. The allocation flips on it.'),
        ('EV tier-1 minimum', C.SEGMENTS['EV']['tier1_minimum'], '-', '-', 'packs',
         'Team: ring-fenced platform commitment. Modelled with an escalation penalty so a shortfall is reported, never relaxed quietly.'),
        ('Air freight premium', C.RECOVERY['air']['premium_per_kit'], 140, 600, '$/kit',
         'Published 2026 estimates put air at roughly 4x to 16x ocean per kg. Tested across that range; the action does not change.'),
        ('Air freight lead time', C.RECOVERY['air']['lead_days'], 3, 7, 'days',
         'Published 2026 transit figures for major lanes, against 20-45 days by ocean.'),
        ('Alternate-source premium', C.RECOVERY['alternate']['premium_per_kit'], 250, 900, '$/kit', 'Team. Tested; no change.'),
        ('Alternate qualification lead', C.RECOVERY['alternate']['lead_days'], 2, 9, 'days', 'Team. Tested; no change.'),
        ('Overtime cost', C.RECOVERY['overtime']['cost_per_pack'], '-', '-', '$/pack', 'Team.'),
        ('Packs at the second DC', C.RECOVERY['reposition']['max_packs'], '-', '-', 'packs',
         'Team, illustrative: safety stock held for another region. Needs confirming with the Industry Partner.'),
        ('Repositioning cost', C.RECOVERY['reposition']['cost_per_pack'], 100, 400, '$/pack',
         'Team: $60 truck transfer + $100 premium to rebuild that buffer later. Tested; no change.'),
        ('Repositioning lead time', C.RECOVERY['reposition']['lead_days'], '-', '-', 'days',
         'Team: domestic truck transfer to the ABC store, then the normal 1-day leg to the customer.'),
        ('EV lost share at day 74', C.SEGMENTS['EV']['lost_share'], 0.0, 0.75, '% of packs owed',
         'Team, illustrative: needs the Industry Partner (customer tolerance). Changes net value, not the plan.'),
        ('Industrial lost share at day 74', C.SEGMENTS['IND']['lost_share'], '-', '-', '% of packs owed',
         'Team, illustrative: an industrial buyer short after the horizon buys elsewhere.'),
        ('Grid lost share at day 74', C.SEGMENTS['GRID']['lost_share'], '-', '-', '% of packs owed',
         'Team, illustrative: project batches slip rather than cancel.'),
        ('Carry-over days after day 74', C.CARRY_DAYS, '-', '-', 'days',
         'Derived from source: next supply is the day-80 shipment, built and delivered by day 82.'),
        ('EV strategic weight (tier 3)', C.SEGMENTS['EV']['strategic_weight'], 0, 500, '$/pack, not money',
         'Governance input owned by Supply Planning with Sales. Default 0 (no value given yet). '
         'At $500/pack the allocation flips to EV. Excluded from all financials.'),
        ('Air freight of cell modules', '-', '-', '-', '-',
         'C1 is lithium-ion (UN3480, Class 9): cargo aircraft only, state of charge at most 30% '
         '(IATA DGR, PI 965). Legal but capacity-restricted, hence the charter assumption on max kits.'),
        ('Industrial demand share', C.IND_SHARE, '-', '-', '% of EV volume',
         'Team derivation rule: 20% of EV horizon volume, spread evenly across the 14 days.'),
        ('Grid storage demand share', C.GRID_SHARE, '-', '-', '% of EV volume',
         'Team derivation rule: 12% of EV horizon volume, in two project batches on days 68 and 74.'),
    ]
    r = 5
    for row in reg:
        for j, v in enumerate(row, start=1):
            c = ws.cell(row=r, column=j, value=v)
            c.font, c.border = BLACK, BOX
            c.alignment = Alignment(wrap_text=True, vertical='top')
            if j in (2, 3, 4) and isinstance(v, float) and v < 1: c.number_format = PCT
        ws.row_dimensions[r].height = 30
        r += 1

    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, 'ABC_digital_twin_results.xlsx')
    try:
        wb.save(path)
    except PermissionError:
        alt = os.path.join(here, 'ABC_digital_twin_results_new.xlsx')
        wb.save(alt)
        print(f'   (the usual file was locked, probably open in Excel - wrote {alt})')
        return alt, _results

    return path, _results


if __name__ == '__main__':
    p, res = build()
    print('written', p)
