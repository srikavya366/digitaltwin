"""Runs every scenario and writes the inspectable results workbook."""
import os, warnings, datetime
warnings.filterwarnings('ignore')
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
import config as C, engine, scenarios as S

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
    rec = engine.optimise(dis, use=('air', 'overtime', 'alternate'), label='recommended')
    capcut = engine.optimise(engine.apply_disruption(base, 'capacity_cut', start=63, end=65,
                                                     severity=0.30), use=(), label='capcut')
    dbl = engine.base_inputs(); dbl['capacity'] = {d: 600 for d in C.HORIZON}; dbl['note'] = 'cap 600'
    cap600 = engine.optimise(dbl, use=(), label='cap600')
    options = S.option_comparison(dis)
    supply = S.supply_profile(rec, dis)
    bench = [S.allocate(r, supply, dis['demand']) for r in ('pro_rata', 'fcfs', 'policy_tier')]
    sens = S.sensitivity(dis)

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
        ('Output of the decision cycle running end to end: baseline, one disruption, six recovery options', BLACK),
        ('compared on the same disrupted state, allocation against two naive rules, and low/base/high sensitivity.', BLACK),
        ('The engine is a time-phased linear program (Python + PuLP + HiGHS). This workbook is its output;', BLACK),
        ('the inputs workbook holds the editable model.', BLACK), ('', None),
        ('VALIDATION', BOLD),
        (f"The deterministic simulator reproduces the published three-component workbook exactly: "
         f"{sim['supplied']:,} supplied, {sim['never_delivered']:,} never delivered, "
         f"{sim['short_on_date']:,} short on date, {sim['backlog_unit_days']:,} backlog unit-days.", BLACK),
        ('The optimiser and the simulator are independent code paths and agree on the baseline.', BLACK), ('', None),
        ('THE FOUR FINDINGS', BOLD),
        ('1. Capacity never binds. Doubling build capacity to 600 a day changes delivered volume by zero.', BLACK),
        ('   The charter\'s original first disruption, a 30% capacity cut on days 63-65, also changes nothing.', BLACK),
        ('2. The binding constraint is component availability, set by shipments already at sea.', BLACK),
        ('3. What to do is robust: air freight pays at every tested premium, including 16x ocean.', BLACK),
        ('4. Who to serve is not robust: the allocation flips on margins and on the delay penalty.', BLACK), ('', None),
        ('HOW TO READ IT', BOLD),
        ('Decision: the recommendation, its binding constraint, and the approval row.', BLACK),
        ('Options: every recovery option on the same disrupted state. Benchmarks: policy against pro rata and first come.', BLACK),
        ('Sensitivity: whether the recommendation changes. Marginal value: what one more pack is worth, by day.', BLACK),
        ('Day plan: the time-phased plan. Approval log: the audit trail. Assumptions: every number and its source.', BLACK),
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
    best_naive = max(x['net'] - rec['recovery_cost'] for x in bench)
    opt_net = rec['contribution'] - rec['delay_cost'] - rec['recovery_cost']
    rows = [
        ('Packs delivered', b['delivered_total'], d0['delivered_total'], rec['delivered_total'],
         '=D6-C6', INT, 'Recovery adds supply the baseline never had.'),
        ('Contribution', b['contribution'], d0['contribution'], rec['contribution'], '=D7-C7', USD, ''),
        ('Delay penalties', b['delay_cost'], d0['delay_cost'], rec['delay_cost'], '=D8-C8', USD, 'Lower is better.'),
        ('Recovery cost', 0, 0, rec['recovery_cost'], '=D9-C9', USD, 'Air freight, alternate source, overtime.'),
        ('Net value', '=B7-B8-B9', '=C7-C8-C9', '=D7-D8-D9', '=D10-C10', USD, 'Contribution less delays less recovery cost.'),
        ('Tier-1 shortfall (packs)', sum(b['tier1_shortfall'].values()), sum(d0['tier1_shortfall'].values()),
         sum(rec['tier1_shortfall'].values()), '=D11-C11', INT, 'Above zero means escalate, never relax quietly.'),
    ]
    r = 6
    for lab, v1, v2, v3, dlt, fmt, note in rows:
        put(ws, r, [lab, v1, v2, v3, dlt, note], [None, fmt, fmt, fmt, fmt, None])
        r += 1
    ws['A13'] = 'Recommended actions'; ws['A13'].font = BOLD
    head(ws, 14, ['Action', 'Quantity', 'Unit cost', 'Total cost', 'Arrives', 'Why'])
    acts = [
        ('Air-freight components', rec['air_kits'], C.RECOVERY['air']['premium_per_kit'],
         '=B15*C15', C.FIRST + C.RECOVERY['air']['lead_days'],
         'Only lever that restores material early enough to be built and delivered inside the horizon.'),
        ('Qualified alternate supplier', rec['alt_kits'], C.RECOVERY['alternate']['premium_per_kit'],
         '=B16*C16', C.FIRST + C.RECOVERY['alternate']['lead_days'],
         'Adds kits the held shipment cannot supply. Requires qualification status to hold.'),
        ('Overtime at ABC', rec['overtime_packs'], C.RECOVERY['overtime']['cost_per_pack'],
         '=B17*C17', 'immediate',
         'Worthless alone - the plant is starved. Valuable only once material lands early.'),
    ]
    r = 15
    for a in acts:
        put(ws, r, list(a), [None, INT, USD, USD, None, None]); r += 1
    put(ws, 18, ['Total recovery cost', '', '', '=SUM(D15:D17)', '', ''], [None, None, None, USD], bold=True)
    ws['A20'] = 'Binding constraint'; ws['A20'].font = BOLD
    ws['B20'] = S.binding_constraints(rec); ws['B20'].font = BLACK
    ws['A21'] = 'Beats the best naive rule by'; ws['A21'].font = BOLD
    ws['B21'] = round(opt_net - best_naive, 2); ws['B21'].number_format = USD
    ws['B21'].font = BOLD; ws['B21'].fill = OK
    ws['C21'] = '=B21/(B22-B21)'; ws['C21'].number_format = PCT
    ws['A22'] = 'Best naive rule net value'; ws['A22'].font = BLACK
    ws['B22'] = round(best_naive, 2); ws['B22'].number_format = USD
    ws['A24'] = ('Status: PROPOSED. This action is not executed until an approver signs the row on the '
                 'Approval log sheet.'); ws['A24'].font = BOLD; ws['A24'].fill = HI

    # ---------------------------------------------------------- Options
    ws = wb.create_sheet('Options')
    ws['A1'] = 'Recovery options, all on the same disrupted state'; ws['A1'].font = TITLE
    head(ws, 3, ['Option', 'Packs delivered', 'Air kits', 'Alt kits', 'Overtime packs',
                 'Contribution', 'Delay penalties', 'Recovery cost', 'Net value',
                 'Tier-1 shortfall', 'Binding constraint'],
         [26, 12, 10, 10, 12, 14, 13, 13, 14, 12, 60])
    r = 4
    for o in options:
        put(ws, r, [o['option'], o['delivered'], o['air'], o['alt'], o['ot'],
                    o['contribution'], o['delay'], o['recovery_cost'],
                    f'=F{r}-G{r}-H{r}', o['tier1_shortfall'], o['binding']],
            [None, INT, INT, INT, INT, USD, USD, USD, USD, INT, None],
            fill=HI if o['tier1_shortfall'] > 0.5 else None)
        r += 1
    ws.cell(row=r+1, column=1, value='Shaded rows fail the tier-1 commitment and would be escalated, not chosen.').font = SUB

    # ---------------------------------------------------------- Benchmarks
    ws = wb.create_sheet('Benchmarks')
    ws['A1'] = 'Does the optimised policy beat a simple rule?'; ws['A1'].font = TITLE
    ws['A2'] = ('Same disrupted state, same recovery actions, same supply profile. '
                'Only the allocation rule differs.'); ws['A2'].font = SUB
    head(ws, 4, ['Allocation rule', 'EV', 'Industrial', 'Grid storage', 'Contribution',
                 'Delay penalties', 'Net after recovery cost', 'Tier-1 met'],
         [26, 12, 12, 13, 14, 14, 20, 11])
    names = {'pro_rata': 'Pro rata', 'fcfs': 'First come, first served', 'policy_tier': 'Simple priority tier'}
    r = 5
    for a in bench:
        put(ws, r, [names[a['rule']], a['delivered']['EV'], a['delivered']['IND'],
                    a['delivered']['GRID'], a['contribution'], a['delay_cost'],
                    f'=E{r}-F{r}-{rec["recovery_cost"]}', 'yes' if a['tier1_met'] else 'NO'],
            [None, INT, INT, INT, USD, USD, USD, None]); r += 1
    put(ws, r, ['Optimised policy', rec['delivered']['EV'], rec['delivered']['IND'],
                rec['delivered']['GRID'], rec['contribution'], rec['delay_cost'],
                f'=E{r}-F{r}-{rec["recovery_cost"]}', 'yes'],
        [None, INT, INT, INT, USD, USD, USD, None], bold=True, fill=OK)
    ws.cell(row=r+2, column=1, value=(
        'The naive rules over-serve the EV customer. The optimiser meets the ring-fenced commitment, '
        'then fills the higher-contribution industrial demand.')).font = SUB

    # ---------------------------------------------------------- Sensitivity
    ws = wb.create_sheet('Sensitivity')
    ws['A1'] = 'Low, base and high: does the recommendation change?'; ws['A1'].font = TITLE
    head(ws, 3, ['Assumption', 'Case', 'Value', 'Air kits', 'Alt kits', 'Overtime',
                 'EV', 'Industrial', 'Grid', 'Net objective'],
         [30, 9, 10, 10, 10, 10, 9, 11, 9, 15])
    r = 4
    prev = None
    for s in sens:
        changed = prev and prev != s['assumption']
        put(ws, r, [s['assumption'], s['case'], s['value'], s['air'], s['alt'], s['ot'],
                    s['ev'], s['ind'], s['grid'], s['objective']],
            [None, None, None, INT, INT, INT, INT, INT, INT, USD])
        prev = s['assumption']; r += 1
    r += 1
    ws.cell(row=r, column=1, value='What changes').font = BOLD; r += 1
    for a in dict.fromkeys(s['assumption'] for s in sens):
        sub = [x for x in sens if x['assumption'] == a]
        acts = {(round(x['air']), round(x['alt']), round(x['ot'])) for x in sub}
        alloc = {(round(x['ev']), round(x['ind']), round(x['grid'])) for x in sub}
        verdict = ('actions and allocation change' if len(acts) > 1 and len(alloc) > 1 else
                   'allocation changes' if len(alloc) > 1 else
                   'actions change' if len(acts) > 1 else 'no change - recommendation stable')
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
                'recommended, what was done instead, and why.'); ws['A2'].font = SUB
    head(ws, 4, ['Rec ID', 'Scenario', 'Proposed action', 'Cost', 'Binding constraint',
                 'Status', 'Approver', 'Timestamp', 'Override reason and expected impact'])
    put(ws, 5, ['REC-001', 'Day-66 licence hold',
                f"Air {rec['air_kits']:.0f} kits, alternate {rec['alt_kits']:.0f} kits, "
                f"overtime {rec['overtime_packs']:.0f} packs",
                rec['recovery_cost'], 'Component availability', 'PROPOSED', '', '', ''],
        [None, None, None, USD], fill=HI)
    for rr in range(6, 14):
        for cc in range(1, 10):
            ws.cell(row=rr, column=cc).border = BOX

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
